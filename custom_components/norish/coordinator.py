"""Data coordinators for Norish."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import NorishApi, NorishApiError, NorishAuthError
from .const import (
    DOMAIN,
    GROCERY_SCAN_INTERVAL,
    MAIN_SLOT_ORDER,
    PLAN_DAYS_AHEAD,
    PLAN_DAYS_BACK,
    PLAN_SCAN_INTERVAL,
    RECIPE_CACHE_TTL,
    RECIPE_SCAN_INTERVAL,
    SLOTS,
)

_LOGGER = logging.getLogger(__name__)


def item_date(item: dict[str, Any]) -> date | None:
    """Date of a planned item ("YYYY-MM-DD", possibly with a time)."""
    raw = item.get("date")
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def item_name(item: dict[str, Any]) -> str:
    """Recipe name, or the text of a note."""
    return item.get("recipeName") or item.get("title") or "?"


def slot_rank(item: dict[str, Any]) -> int:
    slot = item.get("slot")
    return SLOTS.index(slot) if slot in SLOTS else len(SLOTS)


def main_meal(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The meal that stands for the day (dinner first)."""
    for slot in MAIN_SLOT_ORDER:
        for item in items:
            if item.get("slot") == slot:
                return item
    return items[0] if items else None


@dataclass
class PlanData:
    """Planned meals around today, plus where recipe ingredients come from."""

    items: list[dict[str, Any]] = field(default_factory=list)
    # recipeIngredient id -> {"recipe": name, "date": date, "slot": slot}
    ingredient_sources: dict[str, dict[str, Any]] = field(default_factory=dict)

    def for_day(self, day: date) -> list[dict[str, Any]]:
        meals = [i for i in self.items if item_date(i) == day]
        return sorted(meals, key=lambda i: (slot_rank(i), i.get("sortOrder") or 0))


class NorishGroceryCoordinator(DataUpdateCoordinator[list[dict[str, Any]]]):
    """Keeps the shopping list fresh."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: NorishApi) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} groceries",
            update_interval=GROCERY_SCAN_INTERVAL,
        )
        self.api = api

    async def _async_update_data(self) -> list[dict[str, Any]]:
        try:
            return await self.api.get_groceries()
        except NorishAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except NorishApiError as err:
            raise UpdateFailed(str(err)) from err


class NorishPlanCoordinator(DataUpdateCoordinator[PlanData]):
    """Keeps the meal plan (and the recipes in it) fresh."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: NorishApi) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} plan",
            update_interval=PLAN_SCAN_INTERVAL,
        )
        self.api = api
        self._recipe_cache: dict[str, tuple[datetime, dict[str, Any]]] = {}

    async def _recipe(self, recipe_id: str) -> dict[str, Any] | None:
        now = dt_util.utcnow()
        cached = self._recipe_cache.get(recipe_id)
        if cached and now - cached[0] < RECIPE_CACHE_TTL:
            return cached[1]
        try:
            recipe = await self.api.get_recipe(recipe_id)
        except NorishAuthError:
            raise
        except NorishApiError as err:
            _LOGGER.debug("Recipe %s not loaded: %s", recipe_id, err)
            return cached[1] if cached else None
        self._recipe_cache[recipe_id] = (now, recipe)
        return recipe

    async def _async_update_data(self) -> PlanData:
        today = dt_util.now().date()
        try:
            items = await self.api.get_planned(
                today - timedelta(days=PLAN_DAYS_BACK),
                today + timedelta(days=PLAN_DAYS_AHEAD),
            )
            # Earliest upcoming use of a recipe wins; past ones come last.
            ordered = sorted(
                (i for i in items if i.get("recipeId") and item_date(i)),
                key=lambda i: (item_date(i) < today, abs((item_date(i) - today).days)),
            )
            sources: dict[str, dict[str, Any]] = {}
            for item in ordered:
                recipe = await self._recipe(item["recipeId"])
                if not recipe:
                    continue
                for ingredient in recipe.get("recipeIngredients") or []:
                    ing_id = ingredient.get("id")
                    if ing_id and ing_id not in sources:
                        sources[ing_id] = {
                            "recipe": item_name(item),
                            "date": item_date(item),
                            "slot": item.get("slot"),
                        }
        except NorishAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except NorishApiError as err:
            raise UpdateFailed(str(err)) from err

        # Forget recipes that left the plan.
        planned_ids = {i.get("recipeId") for i in items}
        for recipe_id in list(self._recipe_cache):
            if recipe_id not in planned_ids:
                del self._recipe_cache[recipe_id]

        return PlanData(items=items, ingredient_sources=sources)

    def today_main(self, offset: int = 0) -> dict[str, Any] | None:
        if not self.data:
            return None
        day = dt_util.now().date() + timedelta(days=offset)
        return main_meal(self.data.for_day(day))


def pick_image(recipe: dict[str, Any]) -> str | None:
    """First usable image path of a recipe, whatever shape Norish sends."""
    for key in ("recipeImage", "image", "imageUrl", "thumbnail", "coverImage"):
        value = recipe.get(key)
        if isinstance(value, str) and value:
            return value
        if isinstance(value, dict):
            for k in ("url", "path", "src", "image"):
                if isinstance(value.get(k), str) and value[k]:
                    return value[k]
    images = recipe.get("images")
    if isinstance(images, list):
        for img in images:
            if isinstance(img, str) and img:
                return img
            if isinstance(img, dict):
                for k in ("url", "path", "src", "image"):
                    if isinstance(img.get(k), str) and img[k]:
                        return img[k]
    return None


def recipe_name(recipe: dict[str, Any]) -> str:
    return str(recipe.get("name") or recipe.get("title") or "").strip()


class NorishRecipeCoordinator(DataUpdateCoordinator[list[dict[str, Any]]]):
    """All recipes as a light list: id, name, image path."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: NorishApi) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} recipes",
            update_interval=RECIPE_SCAN_INTERVAL,
        )
        self.api = api
        self.sample_keys: list[str] = []

    async def _async_update_data(self) -> list[dict[str, Any]]:
        try:
            raw = await self.api.search_recipes()
        except NorishAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except NorishApiError as err:
            raise UpdateFailed(str(err)) from err
        if raw:
            self.sample_keys = sorted(raw[0].keys())
        out = []
        for rec in raw:
            rid = rec.get("id")
            name = recipe_name(rec)
            if rid and name:
                out.append({"id": str(rid), "name": name, "image": pick_image(rec)})
        return out
