"""The Norish meal plan as a calendar."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import NorishConfigEntry, NorishData
from .api import NorishApiError
from .const import SLOT_NAMES_DE
from .coordinator import NorishPlanCoordinator, item_date, item_name, slot_rank
from .entity import norish_device


def _event(item: dict[str, Any]) -> CalendarEvent | None:
    day = item_date(item)
    if day is None:
        return None
    slot = SLOT_NAMES_DE.get(item.get("slot") or "", item.get("slot") or "")
    details = []
    if item.get("servings"):
        details.append(f"{item['servings']} Portionen")
    if item.get("calories"):
        details.append(f"{round(item['calories'])} kcal")
    return CalendarEvent(
        start=day,
        end=day + timedelta(days=1),
        summary=f"{slot}: {item_name(item)}" if slot else item_name(item),
        description=" · ".join(details) or None,
        uid=str(item.get("id")) if item.get("id") else None,
    )


def _events(items: list[dict[str, Any]]) -> list[CalendarEvent]:
    ordered = sorted(items, key=lambda i: (item_date(i) or date.min, slot_rank(i)))
    return [e for e in (_event(i) for i in ordered) if e]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NorishConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([NorishMealCalendar(entry, entry.runtime_data)])


class NorishMealCalendar(CoordinatorEntity[NorishPlanCoordinator], CalendarEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "meal_plan"

    def __init__(self, entry: NorishConfigEntry, data: NorishData) -> None:
        super().__init__(data.plan)
        self._api = data.api
        self._attr_unique_id = f"{entry.entry_id}_meal_plan"
        self._attr_device_info = norish_device(entry, data.api.base_url)

    @property
    def event(self) -> CalendarEvent | None:
        """Today's (or the next) meal."""
        if not self.coordinator.data:
            return None
        today = dt_util.now().date()
        upcoming = [i for i in self.coordinator.data.items if (item_date(i) or date.min) >= today]
        events = _events(upcoming)
        return events[0] if events else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        start = dt_util.as_local(start_date).date()
        end = dt_util.as_local(end_date).date()
        if (end - start).days > 365:
            end = start + timedelta(days=365)
        try:
            items = await self._api.get_planned(start, end)
        except NorishApiError as err:
            raise HomeAssistantError(f"Norish: {err}") from err
        return _events(items)
