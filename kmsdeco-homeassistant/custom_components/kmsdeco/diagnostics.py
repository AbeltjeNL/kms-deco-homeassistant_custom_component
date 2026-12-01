"""Diagnostics: adapter, settings and the result of the advertising self-check."""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .const import VERSION


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry) -> dict[str, Any]:
    return {
        "version": VERSION,
        "data": dict(entry.data),
        "options": dict(entry.options),
        "hub": entry.runtime_data.hub.diagnostics(),
    }
