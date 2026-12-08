"""Result sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import UnitOfEnergy, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import PlannerEntity
from .planner import PlanResult


def _delay_min(r: PlanResult) -> int | None:
    if r.best_start is None:
        return None
    return max(0, round((r.best_start - dt_util.now()).total_seconds() / 60))


@dataclass(frozen=True, kw_only=True)
class PlanSensorDescription(SensorEntityDescription):
    value_fn: Callable[[PlanResult], Any]
    is_cost: bool = False


SENSORS: tuple[PlanSensorDescription, ...] = (
    PlanSensorDescription(
        key="best_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:clock-start",
        value_fn=lambda r: r.best_start,
    ),
    PlanSensorDescription(
        key="best_finish",
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:clock-end",
        value_fn=lambda r: r.best_end,
    ),
    PlanSensorDescription(
        key="start_delay",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        icon="mdi:timer-sand",
        value_fn=_delay_min,
    ),
    PlanSensorDescription(
        key="estimated_cost",
        icon="mdi:cash",
        suggested_display_precision=3,
        is_cost=True,
        value_fn=lambda r: r.best_cost,
    ),
    PlanSensorDescription(
        key="cost_at_earliest",
        icon="mdi:cash-clock",
        suggested_display_precision=3,
        is_cost=True,
        value_fn=lambda r: r.earliest_cost,
    ),
    PlanSensorDescription(
        key="savings",
        icon="mdi:piggy-bank-outline",
        suggested_display_precision=3,
        is_cost=True,
        value_fn=lambda r: r.savings,
    ),
    PlanSensorDescription(
        key="program_energy",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        icon="mdi:lightning-bolt",
        value_fn=lambda r: r.energy_kwh or None,
    ),
)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    c = entry.runtime_data
    async_add_entities(PlanSensor(c, d) for d in SENSORS)


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


class PlanSensor(PlannerEntity, SensorEntity):
    """One value from the plan."""

    entity_description: PlanSensorDescription

    def __init__(self, coordinator, description: PlanSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def native_unit_of_measurement(self) -> str | None:
        if self.entity_description.is_cost:
            return self.coordinator.unit
        return self.entity_description.native_unit_of_measurement

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.key != "best_start" or self.coordinator.data is None:
            return None
        r = self.coordinator.data
        delay = _delay_min(r)
        return {
            "status": r.status,
            "program": self.coordinator.program,
            "duration_min": r.duration_min,
            "window_start": _iso(r.window_start),
            "window_end": _iso(r.window_end),
            "prices_known_until": _iso(r.price_until),
            "prices_complete": r.prices_complete,
            "start_delay_text": (
                f"{delay // 60} h {delay % 60:02d} min" if delay is not None else None
            ),
            "finish_delay_h": (
                round((r.best_end - dt_util.now()).total_seconds() / 3600, 2)
                if r.best_end
                else None
            ),
            "worst_cost": r.worst_cost,
            "alternatives": r.alternatives,
        }
