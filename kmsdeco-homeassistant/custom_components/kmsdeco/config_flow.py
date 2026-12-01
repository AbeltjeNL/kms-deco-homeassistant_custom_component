"""Config flow for KMSdeco."""
from __future__ import annotations

import os
import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .const import (
    CONF_ADAPTER,
    CONF_DURATION,
    CONF_GROUPS,
    CONF_INTERVAL,
    DEFAULT_DURATION,
    DEFAULT_GROUPS,
    DEFAULT_INTERVAL,
    DEFAULT_NAME,
    DOMAIN,
)
from .hub import async_check_adapter

_GROUP_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=[str(i) for i in range(1, 9)],
        multiple=True,
        mode=SelectSelectorMode.LIST,
        translation_key="groups",
    )
)


def _detect_adapters() -> list[str]:
    try:
        names = os.listdir("/sys/class/bluetooth")
    except OSError:
        return []
    return sorted((n for n in names if re.fullmatch(r"hci\d+", n)), key=lambda n: int(n[3:]))


class KMSDecoConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        adapters = await self.hass.async_add_executor_job(_detect_adapters)
        if user_input is not None:
            adapter = user_input[CONF_ADAPTER].strip()
            if not re.fullmatch(r"hci\d+", adapter):
                errors[CONF_ADAPTER] = "invalid_adapter"
            elif not user_input[CONF_GROUPS]:
                errors[CONF_GROUPS] = "no_groups"
            else:
                groups = sorted(user_input[CONF_GROUPS], key=int)
                await self.async_set_unique_id(f"{adapter}_{'-'.join(groups)}")
                self._abort_if_unique_id_configured()
                if (error := await async_check_adapter(int(adapter[3:]))) is not None:
                    errors["base"] = error
                else:
                    return self.async_create_entry(
                        title=user_input[CONF_NAME],
                        data={CONF_ADAPTER: adapter, CONF_GROUPS: groups},
                    )
        if adapters:
            adapter_selector = SelectSelector(
                SelectSelectorConfig(options=adapters, mode=SelectSelectorMode.DROPDOWN, custom_value=True)
            )
        else:
            adapter_selector = TextSelector()
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default=DEFAULT_NAME): TextSelector(),
                vol.Required(CONF_ADAPTER, default=adapters[0] if adapters else "hci0"): adapter_selector,
                vol.Required(CONF_GROUPS, default=DEFAULT_GROUPS): _GROUP_SELECTOR,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return KMSDecoOptionsFlow()


class KMSDecoOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input[CONF_GROUPS]:
                errors[CONF_GROUPS] = "no_groups"
            else:
                user_input[CONF_GROUPS] = sorted(user_input[CONF_GROUPS], key=int)
                user_input[CONF_DURATION] = int(user_input[CONF_DURATION])
                user_input[CONF_INTERVAL] = int(user_input[CONF_INTERVAL])
                return self.async_create_entry(data=user_input)
        entry = self.config_entry
        current = {
            CONF_GROUPS: entry.options.get(CONF_GROUPS, entry.data[CONF_GROUPS]),
            CONF_DURATION: entry.options.get(CONF_DURATION, DEFAULT_DURATION),
            CONF_INTERVAL: entry.options.get(CONF_INTERVAL, DEFAULT_INTERVAL),
        }
        schema = vol.Schema(
            {
                vol.Required(CONF_GROUPS): _GROUP_SELECTOR,
                vol.Required(CONF_DURATION): NumberSelector(
                    NumberSelectorConfig(
                        min=200, max=5000, step=100, unit_of_measurement="ms", mode=NumberSelectorMode.BOX
                    )
                ),
                vol.Required(CONF_INTERVAL): NumberSelector(
                    NumberSelectorConfig(
                        min=20, max=200, step=5, unit_of_measurement="ms", mode=NumberSelectorMode.BOX
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or current),
            errors=errors,
        )
