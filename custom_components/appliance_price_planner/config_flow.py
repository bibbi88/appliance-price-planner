"""Config flow for Appliance Price Planner."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_EARLIEST,
    CONF_LATEST,
    CONF_PRICE_ENTITY,
    CONF_STEP,
    CONF_WASHDATA_DEVICE,
    DEFAULT_EARLIEST,
    DEFAULT_LATEST,
    DEFAULT_STEP,
    DOMAIN,
    WASHDATA_DOMAIN,
)


def _settings_schema(d: dict[str, Any], with_times: bool = True) -> dict:
    wd_key = (
        vol.Optional(CONF_WASHDATA_DEVICE, description={"suggested_value": d[CONF_WASHDATA_DEVICE]})
        if d.get(CONF_WASHDATA_DEVICE)
        else vol.Optional(CONF_WASHDATA_DEVICE)
    )
    schema = {
        vol.Required(CONF_PRICE_ENTITY, default=d.get(CONF_PRICE_ENTITY, vol.UNDEFINED)): (
            selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor"))
        ),
        wd_key: selector.DeviceSelector(
            selector.DeviceSelectorConfig(integration=WASHDATA_DOMAIN)
        ),
        vol.Required(CONF_STEP, default=d.get(CONF_STEP, DEFAULT_STEP)): selector.NumberSelector(
            selector.NumberSelectorConfig(min=1, max=60, step=1, unit_of_measurement="min")
        ),
    }
    if with_times:
        # Only asked once; afterwards the window is changed with the two time entities.
        schema[vol.Required(CONF_EARLIEST, default=d.get(CONF_EARLIEST, DEFAULT_EARLIEST))] = (
            selector.TimeSelector()
        )
        schema[vol.Required(CONF_LATEST, default=d.get(CONF_LATEST, DEFAULT_LATEST))] = (
            selector.TimeSelector()
        )
    return schema


class PlannerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add one appliance."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            user_input[CONF_STEP] = int(user_input[CONF_STEP])
            name = user_input.pop(CONF_NAME)
            return self.async_create_entry(title=name, data=user_input)

        defaults = {CONF_PRICE_ENTITY: "sensor.nordpool_kwh_fi_eur_3_10_0255"}
        schema = {vol.Required(CONF_NAME, default="Washing machine"): str}
        schema.update(_settings_schema(defaults))
        return self.async_show_form(step_id="user", data_schema=vol.Schema(schema))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return PlannerOptionsFlow()


class PlannerOptionsFlow(OptionsFlow):
    """Change price sensor / WashData device / defaults."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            user_input[CONF_STEP] = int(user_input[CONF_STEP])
            user_input.setdefault(CONF_WASHDATA_DEVICE, None)
            return self.async_create_entry(data=user_input)
        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init", data_schema=vol.Schema(_settings_schema(current, with_times=False))
        )
