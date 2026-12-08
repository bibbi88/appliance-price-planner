"""Appliance Price Planner: cheapest start time for washer / dishwasher."""

from __future__ import annotations

from datetime import timedelta

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import PlannerCoordinator, cost_unit, load_from_profile_sensor
from .planner import build_load, parse_prices, plan, resolve_window

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.TIME,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SERVICE_PLAN = "find_best_start"
SERVICE_SCHEMA = vol.Schema(
    {
        vol.Required("price_entity"): cv.entity_id,
        vol.Optional("program_entity"): cv.entity_id,
        vol.Optional("duration_minutes"): vol.Coerce(float),
        vol.Optional("energy_kwh"): vol.Coerce(float),
        vol.Optional("earliest_start"): cv.time,
        vol.Optional("latest_finish"): cv.time,
        vol.Optional("step_minutes", default=5): vol.All(vol.Coerce(int), vol.Range(1, 60)),
    }
)

type PlannerConfigEntry = ConfigEntry[PlannerCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the one-off planning action."""

    async def _handle_plan(call: ServiceCall) -> ServiceResponse:
        data = call.data
        state = hass.states.get(data["price_entity"])
        if state is None:
            raise ServiceValidationError(f"{data['price_entity']} not found")
        if "program_entity" in data:
            load = load_from_profile_sensor(hass, data["program_entity"])
        else:
            load = build_load(None, None, data.get("duration_minutes"), data.get("energy_kwh"))
        if not load:
            raise ServiceValidationError(
                "Give program_entity (a WashData profile sensor) or both "
                "duration_minutes and energy_kwh"
            )
        now = dt_util.now()
        earliest = data.get("earliest_start")
        latest = data.get("latest_finish")
        if earliest is None and latest is None:
            win_start, win_end = now, now + timedelta(days=2)
        else:
            win_start, win_end = resolve_window(
                now,
                earliest or now.time().replace(second=0, microsecond=0),
                latest or (now - timedelta(minutes=1)).time().replace(second=0, microsecond=0),
            )
        result = plan(
            parse_prices(dict(state.attributes)), load, win_start, win_end, now, data["step_minutes"]
        )
        out = result.as_dict()
        out["cost_unit"] = cost_unit(state.attributes.get("unit_of_measurement"))
        return out

    hass.services.async_register(
        DOMAIN,
        SERVICE_PLAN,
        _handle_plan,
        schema=SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: PlannerConfigEntry) -> bool:
    """Set up one appliance."""
    coordinator = PlannerCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: PlannerConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: PlannerConfigEntry) -> bool:
    """Unload an appliance."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
