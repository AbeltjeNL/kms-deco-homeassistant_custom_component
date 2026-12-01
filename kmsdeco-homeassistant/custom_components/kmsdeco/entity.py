"""Base entity."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN


class KMSDecoEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry, key: str) -> None:
        self.hub = entry.runtime_data.hub
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        groups = ", ".join(str(g) for g in entry.runtime_data.groups)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="KMSdeco",
            model=f"BLE light controller (group {groups})",
        )
