"""The Norish shopping list as a Home Assistant to-do list."""

from __future__ import annotations

from typing import Any

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import NorishConfigEntry, NorishData
from .api import NorishApiError
from .const import CONF_DEFAULT_STORE, WEEKDAYS_DE
from .coordinator import NorishGroceryCoordinator
from .entity import norish_device


UNITS_DE = {
    "gram": "g", "grams": "g", "kilogram": "kg", "kilograms": "kg",
    "milligram": "mg", "milliliter": "ml", "milliliters": "ml",
    "liter": "l", "liters": "l", "centiliter": "cl", "deciliter": "dl",
    "teaspoon": "TL", "teaspoons": "TL", "tablespoon": "EL", "tablespoons": "EL",
    "cup": "Tasse", "cups": "Tassen", "pinch": "Prise", "pinches": "Prisen",
    "piece": "Stück", "pieces": "Stück", "clove": "Zehe", "cloves": "Zehen",
    "stick": "Stange", "sticks": "Stangen", "bulb": "Knolle", "bulbs": "Knollen",
    "can": "Dose", "cans": "Dosen", "package": "Packung", "packages": "Packungen",
    "bunch": "Bund", "bunches": "Bund", "slice": "Scheibe", "slices": "Scheiben",
    "head": "Kopf", "heads": "Köpfe", "sprig": "Zweig", "sprigs": "Zweige",
    "handful": "Handvoll", "dash": "Spritzer", "jar": "Glas", "jars": "Gläser",
    "bottle": "Flasche", "bottles": "Flaschen", "bag": "Beutel", "bags": "Beutel",
    "leaf": "Blatt", "leaves": "Blätter", "cube": "Würfel", "cubes": "Würfel",
}


def _amount(item: dict[str, Any]) -> str | None:
    amount = item.get("amount")
    unit = item.get("unit") or ""
    unit = UNITS_DE.get(unit.strip().lower(), unit)
    if amount in (None, "", 0):
        return unit or None
    try:
        value = float(amount)
        text = f"{value:g}".replace(".", ",")
    except (TypeError, ValueError):
        text = str(amount)
    return f"{text} {unit}".strip()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NorishConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([NorishShoppingList(entry, entry.runtime_data)])


class NorishShoppingList(CoordinatorEntity[NorishGroceryCoordinator], TodoListEntity):
    """Norish groceries; recipe items carry a note which meal they are for."""

    _attr_has_entity_name = True
    _attr_translation_key = "shopping_list"
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
    )

    def __init__(self, entry: NorishConfigEntry, data: NorishData) -> None:
        super().__init__(data.groceries)
        self._data = data
        self._attr_unique_id = f"{entry.entry_id}_shopping_list"
        self._default_store = entry.options.get(CONF_DEFAULT_STORE, "")
        self._attr_device_info = norish_device(entry, data.api.base_url)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # Notes depend on the meal plan, so redraw when it changes.
        self.async_on_remove(
            self._data.plan.async_add_listener(self._handle_coordinator_update)
        )

    def _note(self, item: dict[str, Any]) -> str | None:
        parts: list[str] = []
        if amount := _amount(item):
            parts.append(amount)
        ingredient_id = item.get("recipeIngredientId")
        if ingredient_id:
            plan = self._data.plan.data
            source = plan.ingredient_sources.get(ingredient_id) if plan else None
            if source:
                day = source.get("date")
                when = f" ({WEEKDAYS_DE[day.weekday()]})" if day else ""
                parts.append(f"für {source['recipe']}{when}")
            else:
                parts.append("aus einem Rezept")
        elif item.get("recurringGroceryId"):
            parts.append("regelmäßig")
        return " · ".join(parts) or None

    @property
    def todo_items(self) -> list[TodoItem] | None:
        groceries = self.coordinator.data
        if groceries is None:
            return None
        ordered = sorted(
            groceries, key=lambda g: (bool(g.get("isDone")), g.get("sortOrder") or 0)
        )
        return [
            TodoItem(
                uid=str(g["id"]),
                summary=g.get("name") or "?",
                status=TodoItemStatus.COMPLETED
                if g.get("isDone")
                else TodoItemStatus.NEEDS_ACTION,
                description=self._note(g),
            )
            for g in ordered
            if g.get("id")
        ]

    def _find(self, uid: str) -> dict[str, Any]:
        for grocery in self.coordinator.data or []:
            if str(grocery.get("id")) == uid:
                return grocery
        raise HomeAssistantError("Eintrag nicht mehr auf der Liste.")

    async def async_create_todo_item(self, item: TodoItem) -> None:
        try:
            await self._data.api.add_grocery(
                item.summary or "", store_id=self._default_store or None
            )
        except NorishApiError as err:
            raise HomeAssistantError(f"Norish: {err}") from err
        await self.coordinator.async_refresh()

    async def async_update_todo_item(self, item: TodoItem) -> None:
        grocery = self._find(item.uid or "")
        api = self._data.api
        try:
            if item.summary and item.summary != grocery.get("name"):
                # Norish cannot rename; replace the entry instead.
                await api.add_grocery(
                    item.summary,
                    grocery.get("amount"),
                    grocery.get("unit"),
                    store_id=grocery.get("storeId") or self._default_store or None,
                )
                await api.delete_grocery(grocery["id"], grocery.get("version", 0))
            else:
                done = item.status == TodoItemStatus.COMPLETED
                if done != bool(grocery.get("isDone")):
                    await api.set_grocery_done(grocery["id"], grocery.get("version", 0), done)
        except NorishApiError as err:
            raise HomeAssistantError(f"Norish: {err}") from err
        await self.coordinator.async_refresh()

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        try:
            for uid in uids:
                grocery = self._find(uid)
                await self._data.api.delete_grocery(grocery["id"], grocery.get("version", 0))
        except NorishApiError as err:
            raise HomeAssistantError(f"Norish: {err}") from err
        await self.coordinator.async_refresh()
