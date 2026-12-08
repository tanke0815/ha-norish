"""The Norish integration: meal plan, shopping list and recipes in Home Assistant."""

from __future__ import annotations

from dataclasses import dataclass

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, CONF_URL, Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import NorishApi, NorishApiError
from .const import (
    ATTR_DATE,
    ATTR_FORCE_AI,
    ATTR_TEXT,
    ATTR_RECIPE_ID,
    ATTR_SLOT,
    ATTR_TITLE,
    ATTR_URL,
    DOMAIN,
    SERVICE_IMPORT_RECIPE,
    SERVICE_IMPORT_TEXT,
    SERVICE_PLAN_MEAL,
    SLOTS,
)
from .coordinator import NorishGroceryCoordinator, NorishPlanCoordinator

PLATFORMS = [Platform.CALENDAR, Platform.IMAGE, Platform.SENSOR, Platform.TODO]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class NorishData:
    api: NorishApi
    groceries: NorishGroceryCoordinator
    plan: NorishPlanCoordinator


type NorishConfigEntry = ConfigEntry[NorishData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the services once."""

    def _data() -> NorishData:
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            return entry.runtime_data
        raise HomeAssistantError("Norish ist nicht eingerichtet.")

    async def import_recipe(call: ServiceCall) -> ServiceResponse:
        data = _data()
        try:
            result = await data.api.import_recipe_url(call.data[ATTR_URL])
        except NorishApiError as err:
            raise HomeAssistantError(f"Import fehlgeschlagen: {err}") from err
        if isinstance(result, dict):
            return {"recipe_id": result.get("recipeId"), "status": result.get("status")}
        return {}

    async def import_text(call: ServiceCall) -> ServiceResponse:
        data = _data()
        try:
            result = await data.api.import_recipe_text(
                call.data[ATTR_TEXT], call.data.get(ATTR_FORCE_AI, False)
            )
        except NorishApiError as err:
            raise HomeAssistantError(f"Import fehlgeschlagen: {err}") from err
        if isinstance(result, dict):
            return {"recipe_ids": result.get("recipeIds") or [], "raw": result}
        return {"raw": result}

    async def plan_meal(call: ServiceCall) -> None:
        data = _data()
        if not call.data.get(ATTR_RECIPE_ID) and not call.data.get(ATTR_TITLE):
            raise HomeAssistantError("Bitte recipe_id oder title angeben.")
        try:
            await data.api.plan_meal(
                call.data[ATTR_DATE],
                call.data[ATTR_SLOT],
                recipe_id=call.data.get(ATTR_RECIPE_ID),
                title=call.data.get(ATTR_TITLE),
            )
        except NorishApiError as err:
            raise HomeAssistantError(f"Einplanen fehlgeschlagen: {err}") from err
        await data.plan.async_request_refresh()

    hass.services.async_register(
        DOMAIN,
        SERVICE_IMPORT_RECIPE,
        import_recipe,
        schema=vol.Schema({vol.Required(ATTR_URL): cv.url}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_IMPORT_TEXT,
        import_text,
        schema=vol.Schema(
            {vol.Required(ATTR_TEXT): cv.string, vol.Optional(ATTR_FORCE_AI): cv.boolean}
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_PLAN_MEAL,
        plan_meal,
        schema=vol.Schema(
            {
                vol.Required(ATTR_DATE): cv.date,
                vol.Required(ATTR_SLOT): vol.In(SLOTS),
                vol.Optional(ATTR_RECIPE_ID): cv.string,
                vol.Optional(ATTR_TITLE): cv.string,
            }
        ),
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: NorishConfigEntry) -> bool:
    api = NorishApi(
        async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_API_KEY]
    )
    groceries = NorishGroceryCoordinator(hass, entry, api)
    plan = NorishPlanCoordinator(hass, entry, api)
    await groceries.async_config_entry_first_refresh()
    await plan.async_config_entry_first_refresh()

    entry.runtime_data = NorishData(api=api, groceries=groceries, plan=plan)

    # A recipe ingredient we cannot place means the plan changed: refresh it
    # now instead of waiting up to 10 minutes. Each id is tried once.
    tried: set[str] = set()

    @callback
    def _check_unknown_ingredients() -> None:
        sources = plan.data.ingredient_sources if plan.data else {}
        unknown = {
            g["recipeIngredientId"]
            for g in groceries.data or []
            if g.get("recipeIngredientId") and g["recipeIngredientId"] not in sources
        } - tried
        if unknown:
            tried.update(unknown)
            hass.async_create_task(plan.async_request_refresh())

    entry.async_on_unload(groceries.async_add_listener(_check_unknown_ingredients))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: NorishConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
