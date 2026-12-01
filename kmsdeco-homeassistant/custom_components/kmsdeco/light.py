"""On/off, 4-step dimmer and the 10 light programmes as effects."""
from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import KMSDecoEntity
from .protocol import KEY_DIMMER_FIRST, KEY_MODE_FIRST, KEY_OFF, KEY_ON, MODES

STEP_BRIGHTNESS = (63, 127, 191, 255)


def brightness_to_step(brightness: int) -> int:
    return min(3, max(0, -(-brightness * 4 // 255) - 1))


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([KMSDecoLight(entry)])


class KMSDecoLight(KMSDecoEntity, LightEntity, RestoreEntity):
    _attr_name = None
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_effect_list = MODES

    def __init__(self, entry) -> None:
        super().__init__(entry, "light")
        self._attr_is_on = False
        self._attr_brightness = 255
        self._attr_effect = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self._attr_is_on = last.state == STATE_ON
            if (b := last.attributes.get(ATTR_BRIGHTNESS)) is not None:
                self._attr_brightness = int(b)
            if last.attributes.get(ATTR_EFFECT) in MODES:
                self._attr_effect = last.attributes[ATTR_EFFECT]

    async def async_turn_on(self, **kwargs: Any) -> None:
        keys: list[int] = []
        if not self._attr_is_on:
            keys.append(KEY_ON)
        if ATTR_BRIGHTNESS in kwargs:
            step = brightness_to_step(kwargs[ATTR_BRIGHTNESS])
            keys.append(KEY_DIMMER_FIRST + step)
            self._attr_brightness = STEP_BRIGHTNESS[step]
        if (effect := kwargs.get(ATTR_EFFECT)) in MODES:
            keys.append(KEY_MODE_FIRST + MODES.index(effect))
            self._attr_effect = effect
        if not keys:
            keys.append(KEY_ON)  # already "on" in HA: send again, state may be out of sync
        self.hub.send_keys(*keys)
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.hub.send_keys(KEY_OFF)
        self._attr_is_on = False
        self.async_write_ha_state()
