"""Sensors: today's and tomorrow's meal, open shopping items."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import NorishConfigEntry, NorishData
from .const import SLOT_NAMES_DE
from .const import IMAGE_URL
from .coordinator import (
    NorishGroceryCoordinator,
    NorishPlanCoordinator,
    NorishRecipeCoordinator,
    item_name,
)
from .entity import norish_device


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NorishConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    data = entry.runtime_data
    async_add_entities(
        [
            NorishMealSensor(entry, data, 0, "meal_today"),
            NorishMealSensor(entry, data, 1, "meal_tomorrow"),
            NorishOpenItemsSensor(entry, data),
            NorishRecipesSensor(entry, data),
        ]
    )


class NorishMealSensor(CoordinatorEntity[NorishPlanCoordinator], SensorEntity):
    """Name of the day's main meal; all meals of the day as attributes."""

    _attr_has_entity_name = True

    def __init__(self, entry: NorishConfigEntry, data: NorishData, offset: int, key: str) -> None:
        super().__init__(data.plan)
        self._api = data.api
        self._offset = offset
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = norish_device(entry, data.api.base_url)

    @property
    def native_value(self) -> str | None:
        meal = self.coordinator.today_main(self._offset)
        return item_name(meal)[:255] if meal else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if not self.coordinator.data:
            return {}
        day = dt_util.now().date() + timedelta(days=self._offset)
        meals = self.coordinator.data.for_day(day)
        main = self.coordinator.today_main(self._offset) or {}
        return {
            "recipe_id": main.get("recipeId"),
            "slot": SLOT_NAMES_DE.get(main.get("slot") or ""),
            "servings": main.get("servings"),
            "calories": main.get("calories"),
            "image_url": self._api.absolute_url(main.get("recipeImage")),
            "meals": [
                {
                    "slot": SLOT_NAMES_DE.get(m.get("slot") or "", m.get("slot")),
                    "name": item_name(m),
                    "recipe_id": m.get("recipeId"),
                    "servings": m.get("servings"),
                    "calories": m.get("calories"),
                }
                for m in meals
            ],
        }


class NorishOpenItemsSensor(CoordinatorEntity[NorishGroceryCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "open_items"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "Artikel"

    def __init__(self, entry: NorishConfigEntry, data: NorishData) -> None:
        super().__init__(data.groceries)
        self._attr_unique_id = f"{entry.entry_id}_open_items"
        self._attr_device_info = norish_device(entry, data.api.base_url)

    @property
    def native_value(self) -> int | None:
        if self.coordinator.data is None:
            return None
        return sum(1 for g in self.coordinator.data if not g.get("isDone"))


class NorishRecipesSensor(CoordinatorEntity[NorishRecipeCoordinator], SensorEntity):
    """Number of recipes; the list (id, name, picture) as attribute."""

    _attr_has_entity_name = True
    _attr_translation_key = "recipes"
    _attr_native_unit_of_measurement = "Rezepte"
    _unrecorded_attributes = frozenset({"recipes", "fields"})

    def __init__(self, entry: NorishConfigEntry, data: NorishData) -> None:
        super().__init__(data.recipes)
        self._key = data.image_key
        self._attr_unique_id = f"{entry.entry_id}_recipes"
        self._attr_device_info = norish_device(entry, data.api.base_url)

    @property
    def native_value(self) -> int | None:
        return None if self.coordinator.data is None else len(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "recipes": [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "image": f"{IMAGE_URL.format(r['id'])}?k={self._key}" if r.get("image") else None,
                }
                for r in sorted(self.coordinator.data or [], key=lambda r: r["name"].lower())
            ],
            "fields": self.coordinator.sample_keys,
        }
