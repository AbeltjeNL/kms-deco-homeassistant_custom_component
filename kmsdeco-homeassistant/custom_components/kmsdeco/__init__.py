"""KMSdeco Christmas lights (BLE advertising, no connection)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_ADAPTER,
    CONF_DURATION,
    CONF_GROUPS,
    CONF_INTERVAL,
    DEFAULT_DURATION,
    DEFAULT_INTERVAL,
    DOMAIN,
    VERSION,
)
from .hub import KMSDecoHub

PLATFORMS = [Platform.BUTTON, Platform.LIGHT, Platform.SELECT]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

BRAND_URL = "/kmsdeco_brand"
BRAND_DIR = Path(__file__).parent / "brand"


@dataclass
class KMSDecoData:
    hub: KMSDecoHub
    groups: list[int]


type KMSDecoConfigEntry = ConfigEntry[KMSDecoData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the logo ourselves: the frontend only knows brands.home-assistant.io."""
    await hass.http.async_register_static_paths([StaticPathConfig(BRAND_URL, str(BRAND_DIR), False)])
    add_extra_js_url(hass, f"{BRAND_URL}/kmsdeco-brand.js?v={VERSION}")
    return True


def adapter_index(adapter: str) -> int:
    return int(adapter.removeprefix("hci"))


def groups_from(entry: ConfigEntry) -> list[int]:
    groups = entry.options.get(CONF_GROUPS, entry.data[CONF_GROUPS])
    return sorted(int(g) for g in groups)


async def async_setup_entry(hass: HomeAssistant, entry: KMSDecoConfigEntry) -> bool:
    groups = groups_from(entry)
    mask = 0
    for group in groups:
        mask |= 1 << (group - 1)
    hub = KMSDecoHub(
        hass,
        adapter_index(entry.data[CONF_ADAPTER]),
        mask,
        int(entry.options.get(CONF_DURATION, DEFAULT_DURATION)),
        int(entry.options.get(CONF_INTERVAL, DEFAULT_INTERVAL)),
    )
    entry.runtime_data = KMSDecoData(hub, groups)
    entry.async_create_background_task(hass, hub.run(), f"kmsdeco_{entry.entry_id}")
    entry.async_on_unload(hub.close)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_update_listener(hass: HomeAssistant, entry: KMSDecoConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: KMSDecoConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
