"""Command queue: one broadcast at a time per adapter."""
from __future__ import annotations

import asyncio
import logging
import time

from homeassistant.core import HomeAssistant

from .const import DOMAIN, MAX_QUEUE, MIN_DURATION
from .mgmt import MgmtError, RawAdvertiser
from .protocol import adv_data, control_payload, pair_payload

_LOGGER = logging.getLogger(__name__)


def _adapter_lock(hass: HomeAssistant, index: int) -> asyncio.Lock:
    locks: dict[int, asyncio.Lock] = hass.data.setdefault(DOMAIN, {}).setdefault("locks", {})
    return locks.setdefault(index, asyncio.Lock())


class KMSDecoHub:
    """Queues payloads and broadcasts them one after another."""

    def __init__(
        self,
        hass: HomeAssistant,
        adapter_index: int,
        groups: int,
        duration_ms: int,
        interval_ms: int,
        advertiser: RawAdvertiser | None = None,
    ) -> None:
        self.hass = hass
        self.adapter_index = adapter_index
        self.groups = groups
        self.duration_ms = duration_ms
        self.interval_ms = interval_ms
        self._advertiser = advertiser or RawAdvertiser(adapter_index)
        self._queue: asyncio.Queue[bytes] = asyncio.Queue()
        self._newer = asyncio.Event()  # set while a newer command is waiting
        self.sent = 0
        self.last_error: str | None = None

    def send_keys(self, *keys: int) -> None:
        _LOGGER.debug("hci%s: queue keys %s for group mask 0x%02x", self.adapter_index, keys, self.groups)
        for key in keys:
            self._enqueue(control_payload(key, self.groups))

    def pair(self, group: int) -> None:
        self._enqueue(pair_payload(group))

    def _enqueue(self, payload: bytes) -> None:
        if self._queue.qsize() >= MAX_QUEUE:
            self._queue.get_nowait()  # drop the oldest, like the app replacing a running burst
            _LOGGER.debug("Queue full, dropped oldest command")
        self._queue.put_nowait(payload)
        self._newer.set()

    async def run(self) -> None:
        """Background worker."""
        lock = _adapter_lock(self.hass, self.adapter_index)
        while True:
            payload = await self._queue.get()
            if self._queue.empty():
                self._newer.clear()
            _LOGGER.debug("hci%s: broadcasting %s", self.adapter_index, adv_data(payload).hex())
            started = time.monotonic()
            try:
                async with lock:
                    # Watchdog: one command must never block the queue for good.
                    async with asyncio.timeout(self.duration_ms / 1000 + 15):
                        await self._advertiser.advertise(
                            adv_data(payload),
                            self.duration_ms,
                            self.interval_ms,
                            cut_short=self._newer,
                            min_ms=MIN_DURATION,
                        )
                self.sent += 1
                _LOGGER.debug(
                    "hci%s: done in %.2fs, %d waiting",
                    self.adapter_index,
                    time.monotonic() - started,
                    self._queue.qsize(),
                )
            except (MgmtError, OSError, TimeoutError) as err:
                self.last_error = repr(err)
                self._advertiser.reset()
                _LOGGER.error("Broadcasting KMSdeco command on hci%s failed: %r", self.adapter_index, err)
            except Exception as err:  # never let the worker die  # noqa: BLE001
                self.last_error = repr(err)
                self._advertiser.reset()
                _LOGGER.exception("Unexpected error broadcasting KMSdeco command on hci%s", self.adapter_index)

    def close(self) -> None:
        self._advertiser.close()

    def diagnostics(self) -> dict:
        diag = self._advertiser.diagnostics() if hasattr(self._advertiser, "diagnostics") else {}
        return {
            "adapter": f"hci{self.adapter_index}",
            "group_mask": f"0x{self.groups:02x}",
            "duration_ms": self.duration_ms,
            "interval_ms": self.interval_ms,
            "commands_sent": self.sent,
            "queued": self._queue.qsize(),
            "last_error": self.last_error,
            "advertiser": diag,
        }


async def async_check_adapter(index: int, advertiser: RawAdvertiser | None = None) -> str | None:
    """Return an error key, or None if advertising on this adapter is possible."""
    advertiser = advertiser or RawAdvertiser(index)
    try:
        max_instances, _used = await advertiser.read_features()
    except PermissionError:
        return "no_permission"
    except MgmtError as err:
        if err.status == 0x14:
            return "no_permission"
        if err.status == 0x11:
            return "adapter_not_found"
        if err.status == 0x0F:
            return "not_powered"
        return "not_supported"
    except OSError:
        return "no_bluetooth"
    except TimeoutError:
        return "cannot_connect"
    finally:
        advertiser.close()
    if max_instances == 0:
        return "not_supported"
    return None
