"""Program selector (WashData programs + Manual)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import MANUAL
from .entity import PlannerInputEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([ProgramSelect(entry.runtime_data)])


class ProgramSelect(PlannerInputEntity, SelectEntity, RestoreEntity):
    """Which program to plan for."""

    _attr_icon = "mdi:washing-machine"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "program")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) and last.state not in (
            "unknown",
            "unavailable",
        ):
            self.coordinator.program = last.state
            await self.coordinator.async_refresh()

    @property
    def options(self) -> list[str]:
        opts = [MANUAL, *sorted(self.coordinator.programs)]
        if self.coordinator.program and self.coordinator.program not in opts:
            opts.append(self.coordinator.program)  # keep a vanished program visible
        return opts

    @property
    def current_option(self) -> str | None:
        return self.coordinator.program

    async def async_select_option(self, option: str) -> None:
        self.coordinator.program = option
        self.async_write_ha_state()
        await self.coordinator.async_refresh()
