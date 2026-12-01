"""Read-only HCI monitor (like `btmon`) to verify what the kernel really sends to the controller."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import struct
from dataclasses import dataclass, field

from .mgmt import open_hci_socket

_LOGGER = logging.getLogger(__name__)

HCI_CHANNEL_MONITOR = 2
_MON_HDR = struct.Struct("<HHH")
MON_COMMAND = 2
MON_EVENT = 3

OP_LE_SET_ADV_PARAMS = 0x2006
OP_LE_SET_ADV_DATA = 0x2008
OP_LE_SET_ADV_ENABLE = 0x200A
OP_LE_SET_EXT_ADV_PARAMS = 0x2036
OP_LE_SET_EXT_ADV_DATA = 0x2037
OP_LE_SET_EXT_ADV_ENABLE = 0x2039
_WATCHED = {
    OP_LE_SET_ADV_PARAMS: "LE Set Advertising Parameters",
    OP_LE_SET_ADV_DATA: "LE Set Advertising Data",
    OP_LE_SET_ADV_ENABLE: "LE Set Advertising Enable",
    OP_LE_SET_EXT_ADV_PARAMS: "LE Set Extended Advertising Parameters",
    OP_LE_SET_EXT_ADV_DATA: "LE Set Extended Advertising Data",
    OP_LE_SET_EXT_ADV_ENABLE: "LE Set Extended Advertising Enable",
}


@dataclass
class AdvCapture:
    adv_data: list[bytes] = field(default_factory=list)
    interval_ms: float | None = None
    properties: int | None = None
    enabled: bool = False
    failures: list[tuple[str, int]] = field(default_factory=list)

    def describe(self) -> str:
        parts = [f"data={[d.hex() for d in self.adv_data]}"]
        if self.interval_ms is not None:
            parts.append(f"interval={self.interval_ms:.1f}ms")
        if self.properties is not None:
            parts.append(f"props=0x{self.properties:04x}")
        parts.append(f"enabled={self.enabled}")
        if self.failures:
            parts.append("failed=" + ", ".join(f"{n} (HCI status 0x{s:02x})" for n, s in self.failures))
        return " ".join(parts)


def parse(packets: list[tuple[int, bytes]]) -> AdvCapture:
    """Parse (monitor opcode, payload) tuples of one controller."""
    cap = AdvCapture()
    for mon_op, p in packets:
        if mon_op == MON_COMMAND and len(p) >= 3:
            op, plen = struct.unpack_from("<HB", p)
            prm = p[3 : 3 + plen]
            if op == OP_LE_SET_ADV_DATA and prm:
                cap.adv_data.append(bytes(prm[1 : 1 + prm[0]]))
            elif op == OP_LE_SET_EXT_ADV_DATA and len(prm) >= 4:
                cap.adv_data.append(bytes(prm[4 : 4 + prm[3]]))
            elif op == OP_LE_SET_ADV_PARAMS and len(prm) >= 5:
                cap.interval_ms = struct.unpack_from("<H", prm)[0] * 0.625
                cap.properties = prm[4]
            elif op == OP_LE_SET_EXT_ADV_PARAMS and len(prm) >= 9:
                cap.properties = struct.unpack_from("<H", prm, 1)[0]
                cap.interval_ms = int.from_bytes(prm[3:6], "little") * 0.625
            elif op in (OP_LE_SET_ADV_ENABLE, OP_LE_SET_EXT_ADV_ENABLE) and prm and prm[0]:
                cap.enabled = True
        elif mon_op == MON_EVENT and len(p) >= 2:
            code = p[0]
            if code == 0x0E and len(p) >= 6:  # Command Complete: ncmd, opcode, status
                op, status = struct.unpack_from("<HB", p, 3)
            elif code == 0x0F and len(p) >= 6:  # Command Status: status, ncmd, opcode
                status, op = p[2], struct.unpack_from("<H", p, 4)[0]
            else:
                continue
            if op in _WATCHED and status:
                cap.failures.append((_WATCHED[op], status))
    return cap


class HciMonitor:
    """Collect HCI traffic of one controller while active. Silently does nothing without permission."""

    def __init__(self, index: int, sock: socket.socket | None = None) -> None:
        self.index = index
        self._sock = sock
        self._task: asyncio.Task | None = None
        self.packets: list[tuple[int, bytes]] = []
        self.available = False

    async def __aenter__(self) -> HciMonitor:
        try:
            if self._sock is None:
                self._sock = open_hci_socket(HCI_CHANNEL_MONITOR)
        except OSError as err:
            _LOGGER.debug("HCI monitor not available (needs NET_RAW): %s", err)
            return self
        self.available = True
        self._task = asyncio.get_running_loop().create_task(self._reader())
        return self

    async def _reader(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            pkt = await loop.sock_recv(self._sock, 2048)
            if len(pkt) < _MON_HDR.size:
                continue
            mon_op, index, length = _MON_HDR.unpack_from(pkt)
            if index == self.index and mon_op in (MON_COMMAND, MON_EVENT):
                self.packets.append((mon_op, pkt[_MON_HDR.size : _MON_HDR.size + length]))

    async def __aexit__(self, *exc) -> None:
        if self._task is not None:
            await asyncio.sleep(0.05)  # let the last events arrive
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        if self._sock is not None:
            self._sock.close()
            self._sock = None

    def result(self) -> AdvCapture:
        return parse(self.packets)
