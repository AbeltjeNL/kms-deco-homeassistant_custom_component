"""Speed and timer selects."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import KMSDecoEntity
from .protocol import (
    KEY_SPEED_FIRST,
    KEY_TIMER_4H,
    KEY_TIMER_6H,
    KEY_TIMER_8H,
    KEY_TIMER_CYCLE,
    KEY_TIMER_OFF,
)

SPEEDS = {"1": KEY_SPEED_FIRST, "2": KEY_SPEED_FIRST + 1, "3": KEY_SPEED_FIRST + 2, "4": KEY_SPEED_FIRST + 3}
TIMERS = {
    "off": KEY_TIMER_OFF,
    "4h": KEY_TIMER_4H,
    "6h": KEY_TIMER_6H,
    "8h": KEY_TIMER_8H,
    "cycle": KEY_TIMER_CYCLE,
}


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities(
        [
            KMSDecoSelect(entry, "speed", SPEEDS, None, "mdi:speedometer"),
            KMSDecoSelect(entry, "timer", TIMERS, EntityCategory.CONFIG, "mdi:timer-outline"),
        ]
    )


class KMSDecoSelect(KMSDecoEntity, SelectEntity, RestoreEntity):
    def __init__(self, entry, key: str, keys: dict[str, int], category, icon: str) -> None:
        super().__init__(entry, key)
        self._keys = keys
        self._attr_translation_key = key
        self._attr_options = list(keys)
        self._attr_current_option = None
        self._attr_entity_category = category
        self._attr_icon = icon

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None and last.state in self._keys:
            self._attr_current_option = last.state

    async def async_select_option(self, option: str) -> None:
        self.hub.send_keys(self._keys[option])
        self._attr_current_option = option
        self.async_write_ha_state()
