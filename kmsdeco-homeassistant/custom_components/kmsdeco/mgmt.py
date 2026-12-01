"""Minimal client for the Linux Bluetooth management API (MGMT) to send raw advertisements.

BlueZ' D-Bus advertising API may add a Flags AD structure in front of the
manufacturer data. The KMSdeco frame only works when the manufacturer data is
the first (and only) AD structure, so the kernel's MGMT socket is used directly:
with advertising flags 0 the kernel transmits the data exactly as given.
This needs the NET_ADMIN capability, which Home Assistant (OS/Supervised and a
correctly configured container) already has for its own Bluetooth support.
"""
from __future__ import annotations

import asyncio
import contextlib
import ctypes
import ctypes.util
import logging
import os
import socket
import struct

_LOGGER = logging.getLogger(__name__)

AF_BLUETOOTH = 31
BTPROTO_HCI = 1
HCI_DEV_NONE = 0xFFFF
HCI_CHANNEL_CONTROL = 3

MGMT_OP_READ_ADV_FEATURES = 0x003D
MGMT_OP_ADD_ADVERTISING = 0x003E
MGMT_OP_REMOVE_ADVERTISING = 0x003F
MGMT_OP_ADD_EXT_ADV_PARAMS = 0x0054
MGMT_OP_ADD_EXT_ADV_DATA = 0x0055

MGMT_EV_CMD_COMPLETE = 0x0001
MGMT_EV_CMD_STATUS = 0x0002

MGMT_ADV_PARAM_TIMEOUT = 1 << 13
MGMT_ADV_PARAM_INTERVALS = 1 << 14

MGMT_STATUS_SUCCESS = 0x00
MGMT_STATUS_UNKNOWN_COMMAND = 0x01
MGMT_STATUS_BUSY = 0x0A
MGMT_STATUS_NOT_SUPPORTED = 0x0C
MGMT_STATUS_INVALID_PARAMS = 0x0D
MGMT_STATUS_NOT_POWERED = 0x0F
MGMT_STATUS_INVALID_INDEX = 0x11
MGMT_STATUS_PERMISSION_DENIED = 0x14

_HEADER = struct.Struct("<HHH")
_RESPONSE_TIMEOUT = 3.0


class MgmtError(Exception):
    """A MGMT command failed."""

    def __init__(self, opcode: int, status: int) -> None:
        super().__init__(f"MGMT command 0x{opcode:04x} failed with status 0x{status:02x}")
        self.opcode = opcode
        self.status = status


class _SockaddrHci(ctypes.Structure):
    _fields_ = [
        ("hci_family", ctypes.c_ushort),
        ("hci_dev", ctypes.c_ushort),
        ("hci_channel", ctypes.c_ushort),
    ]


def open_mgmt_socket() -> socket.socket:
    """Open a non-blocking socket on the HCI control (MGMT) channel."""
    return open_hci_socket(HCI_CHANNEL_CONTROL)


def open_hci_socket(channel: int) -> socket.socket:
    """Open a non-blocking HCI socket bound to all controllers on `channel`."""
    sock = socket.socket(
        AF_BLUETOOTH, socket.SOCK_RAW | socket.SOCK_CLOEXEC | socket.SOCK_NONBLOCK, BTPROTO_HCI
    )
    addr = _SockaddrHci(AF_BLUETOOTH, HCI_DEV_NONE, channel)
    libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    if libc.bind(sock.fileno(), ctypes.byref(addr), ctypes.sizeof(addr)) != 0:
        err = ctypes.get_errno()
        sock.close()
        raise OSError(err, os.strerror(err))
    return sock


class MgmtClient:
    """Send MGMT commands one at a time and wait for their reply."""

    def __init__(self, socket_factory=None) -> None:
        self._sock: socket.socket | None = None
        self._socket_factory = socket_factory or open_mgmt_socket
        self._lock = asyncio.Lock()

    def close(self) -> None:
        if self._sock is not None:
            self._sock.close()
            self._sock = None

    async def command(self, opcode: int, index: int, params: bytes = b"") -> bytes:
        """Send a command and return the reply parameters (raises MgmtError on failure)."""
        async with self._lock:
            if self._sock is None:
                self._sock = self._socket_factory()
            loop = asyncio.get_running_loop()
            started = loop.time()
            try:
                return await self._exchange(loop, opcode, index, params)
            except MgmtError as err:
                _LOGGER.debug("MGMT 0x%04x hci%s -> status 0x%02x", opcode, index, err.status)
                raise
            except BaseException:
                # Timeout/cancel/socket error: a late reply could be mistaken for the next
                # command's answer, so start over with a fresh socket.
                _LOGGER.debug("MGMT 0x%04x hci%s: no reply, reopening socket", opcode, index)
                self.close()
                raise
            finally:
                _LOGGER.debug("MGMT 0x%04x hci%s took %.0f ms", opcode, index, (loop.time() - started) * 1000)

    def _drain(self) -> int:
        """Discard everything queued on the socket.

        The kernel copies every MGMT event (e.g. Device Found while Home Assistant scans) to all
        management sockets. Unread, they fill the receive buffer and the reply to our next
        command gets dropped.
        """
        dropped = 0
        while True:
            try:
                data = self._sock.recv(1024)
            except (BlockingIOError, InterruptedError):
                return dropped
            if not data:
                return dropped
            dropped += 1

    async def _exchange(self, loop, opcode: int, index: int, params: bytes) -> bytes:
        if dropped := self._drain():
            _LOGGER.debug("MGMT socket: discarded %d queued events", dropped)
        await loop.sock_sendall(self._sock, _HEADER.pack(opcode, index, len(params)) + params)
        async with asyncio.timeout(_RESPONSE_TIMEOUT):
            while True:
                packet = await loop.sock_recv(self._sock, 1024)
                if len(packet) < _HEADER.size + 3:
                    continue
                event, ev_index, _length = _HEADER.unpack_from(packet)
                if event not in (MGMT_EV_CMD_COMPLETE, MGMT_EV_CMD_STATUS) or ev_index != index:
                    continue  # unsolicited event (device found, advertising added, ...)
                ev_opcode, status = struct.unpack_from("<HB", packet, _HEADER.size)
                if ev_opcode != opcode:
                    continue
                if status != MGMT_STATUS_SUCCESS:
                    raise MgmtError(opcode, status)
                if event == MGMT_EV_CMD_STATUS:
                    continue  # pending; the Command Complete follows
                return packet[_HEADER.size + 3 :]


class RawAdvertiser:
    """Broadcast raw legacy advertising data on one adapter via MGMT advertising instances."""

    def __init__(self, index: int, client: MgmtClient | None = None, monitor_factory=None) -> None:
        self.index = index
        self._client = client or MgmtClient()
        self._use_ext_params = True
        self._min_interval_ms = 0  # raised to 100 ms if the controller rejects fast intervals
        self._monitor_factory = monitor_factory
        self._verified = False  # first broadcast is checked with the HCI monitor
        self._flags_suffix = b""  # set when the kernel inserts a Flags AD in front of our data
        self.last_check: str = "not checked yet"

    def close(self) -> None:
        self._client.close()

    def reset(self) -> None:
        """Drop the MGMT socket after an error; the next command opens a new one."""
        self._client.close()

    def diagnostics(self) -> dict:
        return {
            "verified": self._verified,
            "flags_moved_behind_data": self._flags_suffix.hex() or None,
            "extended_params_supported": self._use_ext_params,
            "min_interval_ms": self._min_interval_ms or None,
            "last_check": self.last_check,
        }

    async def read_features(self) -> tuple[int, list[int]]:
        """Return (max instances, instances in use)."""
        reply = await self._client.command(MGMT_OP_READ_ADV_FEATURES, self.index)
        _flags, _max_adv, _max_rsp, max_instances, num = struct.unpack_from("<IBBBB", reply)
        return max_instances, list(reply[8 : 8 + num])

    async def _pick_instance(self) -> int:
        max_instances, used = await self.read_features()
        if max_instances == 0:
            raise MgmtError(MGMT_OP_READ_ADV_FEATURES, MGMT_STATUS_NOT_SUPPORTED)
        free = [i for i in range(max_instances, 0, -1) if i not in used]
        if not free:  # never overwrite an instance that BlueZ or another program uses
            raise MgmtError(MGMT_OP_READ_ADV_FEATURES, MGMT_STATUS_BUSY)
        # Highest free instance: BlueZ hands out instances from 1 upwards.
        return free[0]

    async def advertise(
        self,
        data: bytes,
        duration_ms: int,
        interval_ms: int,
        cut_short: asyncio.Event | None = None,
        min_ms: int = 300,
    ) -> None:
        """Advertise `data` for `duration_ms` (or until `cut_short` is set, but at least `min_ms`)."""
        check = not self._verified or _LOGGER.isEnabledFor(logging.DEBUG)
        if not check:
            await self._advertise(data, duration_ms, interval_ms, cut_short, min_ms)
            return
        if self._monitor_factory is None:
            from .hcimon import HciMonitor  # noqa: PLC0415

            self._monitor_factory = HciMonitor
        async with self._monitor_factory(self.index) as monitor:
            await self._advertise(data, duration_ms, interval_ms, cut_short, min_ms)
        if not monitor.available:
            self.last_check = "HCI monitor not available (no NET_RAW), could not verify"
            self._verified = True
            return
        cap = monitor.result()
        self.last_check = cap.describe()
        _LOGGER.debug("hci%s controller got: %s", self.index, cap.describe())
        sent = data + self._flags_suffix
        got = cap.adv_data[-1] if cap.adv_data else None
        if cap.failures:
            _LOGGER.warning("hci%s rejected advertising: %s", self.index, cap.describe())
        elif got is None:
            _LOGGER.debug("hci%s: no advertising data seen on the HCI monitor", self.index)
        elif got == sent:
            if not self._verified:
                _LOGGER.info("hci%s: advertising verified (%s)", self.index, cap.describe())
            self._verified = True
        elif not self._flags_suffix and got.endswith(data) and len(got) == len(data) + 3 and got[:2] == b"\x02\x01":
            # The kernel adds Flags when BR/EDR is disabled on the adapter. It skips that when the
            # data already holds a Flags AD, so put one *behind* the KMSdeco data and send again.
            self._flags_suffix = got[:3]
            _LOGGER.warning(
                "hci%s: kernel inserted Flags (%s) before the KMSdeco data; moving them behind it",
                self.index,
                got[:3].hex(),
            )
            await self.advertise(data, duration_ms, interval_ms, cut_short, min_ms)
        else:
            _LOGGER.warning(
                "hci%s: controller got %s instead of %s; the lights will probably not react",
                self.index,
                got.hex(),
                sent.hex(),
            )
            self._verified = True  # don't keep monitoring every command without debug logging

    async def _advertise(
        self, data: bytes, duration_ms: int, interval_ms: int, cut_short: asyncio.Event | None, min_ms: int
    ) -> None:
        data = data + self._flags_suffix
        # Re-check every time: adding an instance that BlueZ already uses would replace it.
        instance = await self._pick_instance()
        timeout_s = max(1, -(-duration_ms // 1000) + 1)  # kernel safety net if we never remove it
        interval_ms = max(interval_ms, self._min_interval_ms)
        try:
            await self._add(instance, data, timeout_s, interval_ms)
        except MgmtError as err:
            # Bluetooth 4.x controllers only allow >= 100 ms for non-connectable advertising
            if not self._use_ext_params or interval_ms >= 100 or err.opcode != MGMT_OP_ADD_EXT_ADV_DATA:
                raise
            _LOGGER.warning("hci%s rejected a %d ms advertising interval, using 100 ms", self.index, interval_ms)
            self._min_interval_ms = 100
            await self._add(instance, data, timeout_s, 100)
        try:
            await self._on_air(duration_ms, cut_short, min_ms)
        finally:
            try:
                await self._client.command(MGMT_OP_REMOVE_ADVERTISING, self.index, bytes((instance,)))
            except MgmtError as err:
                if err.status != MGMT_STATUS_INVALID_PARAMS:  # already gone (timeout)
                    raise
            finally:
                # Don't keep the socket open while idle: it would fill up with scan events.
                self._client.close()

    @staticmethod
    async def _on_air(duration_ms: int, cut_short: asyncio.Event | None, min_ms: int) -> None:
        """Like the app: a newer command replaces the running one, after a few packets went out."""
        first = min(min_ms, duration_ms)
        await asyncio.sleep(first / 1000)
        remaining = (duration_ms - first) / 1000
        if remaining <= 0:
            return
        if cut_short is None:
            await asyncio.sleep(remaining)
            return
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(remaining):
                await cut_short.wait()

    async def _add(self, instance: int, data: bytes, timeout_s: int, interval_ms: int) -> None:
        if self._use_ext_params:
            units = max(0x20, round(interval_ms / 0.625))
            params = struct.pack(
                "<BIHHIIb",
                instance,
                MGMT_ADV_PARAM_TIMEOUT | MGMT_ADV_PARAM_INTERVALS,  # adv flags 0: no Flags AD, not connectable
                0,
                timeout_s,
                units,
                units + 16,  # +10 ms window
                0,
            )
            try:
                await self._client.command(MGMT_OP_ADD_EXT_ADV_PARAMS, self.index, params)
            except MgmtError as err:
                if err.status != MGMT_STATUS_UNKNOWN_COMMAND:
                    raise
                _LOGGER.warning(
                    "Kernel does not support MGMT Add Extended Advertising Parameters; "
                    "falling back to the default (slow) advertising interval"
                )
                self._use_ext_params = False
            else:
                try:
                    await self._client.command(
                        MGMT_OP_ADD_EXT_ADV_DATA,
                        self.index,
                        struct.pack("<BBB", instance, len(data), 0) + data,
                    )
                except MgmtError:
                    await self._safe_remove(instance)
                    raise
                return
        params = struct.pack("<BIHHBB", instance, 0, 0, timeout_s, len(data), 0) + data
        await self._client.command(MGMT_OP_ADD_ADVERTISING, self.index, params)

    async def _safe_remove(self, instance: int) -> None:
        with contextlib.suppress(MgmtError, OSError, TimeoutError):
            await self._client.command(MGMT_OP_REMOVE_ADVERTISING, self.index, bytes((instance,)))
