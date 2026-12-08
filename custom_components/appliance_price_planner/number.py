"""Manual program length / energy (used when program = Manual)."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import UnitOfEnergy, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import PlannerInputEntity

# key, coordinator attribute, min, max, step, unit, icon
_NUMBERS = (
    ("manual_duration", "manual_duration", 10, 600, 5, UnitOfTime.MINUTES, "mdi:timer-outline"),
    ("manual_energy", "manual_energy", 0.05, 5, 0.05, UnitOfEnergy.KILO_WATT_HOUR, "mdi:lightning-bolt"),
)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities(ManualNumber(entry.runtime_data, *n) for n in _NUMBERS)


class ManualNumber(PlannerInputEntity, NumberEntity, RestoreEntity):
    """A manual program parameter."""

    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, key, attr, vmin, vmax, step, unit, icon) -> None:
        super().__init__(coordinator, key)
        self._coord_attr = attr
        self._attr_native_min_value = vmin
        self._attr_native_max_value = vmax
        self._attr_native_step = step
        self._attr_native_unit_of_measurement = unit
        self._attr_icon = icon

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None:
            try:
                setattr(self.coordinator, self._coord_attr, float(last.state))
            except ValueError:
                return
            await self.coordinator.async_refresh()

    @property
    def native_value(self) -> float:
        return getattr(self.coordinator, self._coord_attr)

    async def async_set_native_value(self, value: float) -> None:
        setattr(self.coordinator, self._coord_attr, float(value))
        self.async_write_ha_state()
        await self.coordinator.async_refresh()
