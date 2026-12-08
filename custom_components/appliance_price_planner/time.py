"""Window start / latest finish."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import PlannerInputEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    c = entry.runtime_data
    async_add_entities([WindowTime(c, "earliest_start"), WindowTime(c, "latest_finish")])


class WindowTime(PlannerInputEntity, TimeEntity, RestoreEntity):
    """Daily window boundary."""

    _attr_icon = "mdi:clock-outline"

    def __init__(self, coordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._attr = "earliest" if key == "earliest_start" else "latest"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None:
            try:
                setattr(self.coordinator, self._attr, time.fromisoformat(last.state))
            except ValueError:
                return
            await self.coordinator.async_refresh()

    @property
    def native_value(self) -> time:
        return getattr(self.coordinator, self._attr)

    async def async_set_value(self, value: time) -> None:
        setattr(self.coordinator, self._attr, value)
        self.async_write_ha_state()
        await self.coordinator.async_refresh()
