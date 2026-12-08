"""Coordinator: reads prices + program data and runs the planner."""

from __future__ import annotations

from datetime import time, timedelta
import logging
import re
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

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
    MANUAL,
    WASHDATA_DOMAIN,
)
from .planner import PlanResult, build_load, parse_prices, plan, resolve_window

_LOGGER = logging.getLogger(__name__)

# WashData names its per-program sensors "Profile <name> Count" (en),
# "Antal cykler för profil <name>" (sv) and "Profiilin <name> syklimäärä" (fi).
_NAME_PATTERNS = (
    re.compile(r"^Profile (.+) Count$"),
    re.compile(r"^Antal cykler för profil (.+)$"),
    re.compile(r"^Profiilin (.+) syklimäärä$"),
)


def parse_time(value: Any, default: str) -> time:
    """Accept 'HH:MM' or 'HH:MM:SS'."""
    try:
        return time.fromisoformat(str(value))
    except (TypeError, ValueError):
        return time.fromisoformat(default)


def program_name(friendly: str, device_name: str | None) -> str:
    """Turn a WashData profile sensor name into the plain program name."""
    name = friendly.strip()
    if device_name and name.startswith(device_name):
        name = name[len(device_name):].strip()
    for pat in _NAME_PATTERNS:
        if m := pat.match(name):
            return m.group(1).strip()
    return name


def find_washdata_programs(hass: HomeAssistant, device_id: str | None) -> dict[str, str]:
    """Return {program name: profile sensor entity_id} for a WashData device."""
    if not device_id:
        return {}
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get(device_id)
    if device is None:
        return {}
    device_name = device.name_by_user or device.name
    ent_reg = er.async_get(hass)
    programs: dict[str, str] = {}
    for entry in er.async_entries_for_device(ent_reg, device_id, include_disabled_entities=False):
        if entry.platform != WASHDATA_DOMAIN or "_profile_count_" not in (entry.unique_id or ""):
            continue
        state = hass.states.get(entry.entity_id)
        friendly = (
            (state.attributes.get("friendly_name") if state else None)
            or entry.name
            or entry.original_name
            or entry.entity_id
        )
        programs[program_name(str(friendly), device_name)] = entry.entity_id
    return programs


def load_from_profile_sensor(hass: HomeAssistant, entity_id: str) -> list[float]:
    """Build a per-minute load curve from a WashData profile sensor."""
    state = hass.states.get(entity_id)
    if state is None:
        return []
    a = state.attributes
    return build_load(
        a.get("power_profile"),
        a.get("power_profile_interval_min"),
        a.get("average_length_min"),
        a.get("average_consumption_kwh"),
    )


def cost_unit(price_unit: str | None) -> str | None:
    """'EUR/kWh' -> 'EUR'."""
    if not price_unit:
        return None
    return price_unit.split("/")[0].strip() or None


class PlannerCoordinator(DataUpdateCoordinator[PlanResult]):
    """Recalculate the plan every minute and on input changes."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(minutes=1),
            config_entry=entry,
        )
        cfg = {**entry.data, **entry.options}
        self.price_entity: str = cfg[CONF_PRICE_ENTITY]
        self.device_id: str | None = cfg.get(CONF_WASHDATA_DEVICE) or None
        self.step: int = int(cfg.get(CONF_STEP, DEFAULT_STEP))
        self.earliest: time = parse_time(cfg.get(CONF_EARLIEST), DEFAULT_EARLIEST)
        self.latest: time = parse_time(cfg.get(CONF_LATEST), DEFAULT_LATEST)
        self.program: str | None = None  # None = not chosen yet
        self.manual_duration: float = 120.0
        self.manual_energy: float = 1.0
        self.programs: dict[str, str] = {}
        self.unit: str | None = None

    async def _async_update_data(self) -> PlanResult:
        self.programs = find_washdata_programs(self.hass, self.device_id)
        if self.program is None:
            self.program = sorted(self.programs)[0] if self.programs else MANUAL

        state = self.hass.states.get(self.price_entity)
        if state is None:
            raise UpdateFailed(f"Price sensor {self.price_entity} not found")
        self.unit = cost_unit(state.attributes.get("unit_of_measurement"))
        slots = parse_prices(dict(state.attributes))

        if self.program != MANUAL and self.program in self.programs:
            load = load_from_profile_sensor(self.hass, self.programs[self.program])
        elif self.program != MANUAL:
            load = []  # selected program no longer exists
        else:
            load = build_load(None, None, self.manual_duration, self.manual_energy)

        now = dt_util.now()
        win_start, win_end = resolve_window(now, self.earliest, self.latest)
        result = plan(slots, load, win_start, win_end, now, self.step)
        if result.status == "no_load" and self.program != MANUAL:
            result.status = (
                "program_not_found" if self.program not in self.programs else "program_not_learned"
            )
        return result
