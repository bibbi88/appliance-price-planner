"""'Start now' signal for automations."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import PlannerEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([StartNow(entry.runtime_data)])


class StartNow(PlannerEntity, BinarySensorEntity):
    """On during the planned start slot (best start + step length)."""

    _attr_icon = "mdi:play-circle-outline"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "start_now")

    @property
    def is_on(self) -> bool:
        r = self.coordinator.data
        if r is None or r.best_start is None:
            return False
        now = dt_util.now()
        return r.best_start <= now < r.best_start + timedelta(minutes=max(self.coordinator.step, 1))
