"""Pairing buttons ('Device Setting' in the app)."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import KMSDecoEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities(KMSDecoPairButton(entry, g) for g in entry.runtime_data.groups)


class KMSDecoPairButton(KMSDecoEntity, ButtonEntity):
    _attr_translation_key = "pair"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:link-variant"

    def __init__(self, entry, group: int) -> None:
        super().__init__(entry, f"pair_{group}")
        self._group = group
        self._attr_translation_placeholders = {"group": str(group)}

    async def async_press(self) -> None:
        self.hub.pair(self._group)
