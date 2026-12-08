"""Config flow for Norish."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import NorishApi, NorishAuthError, NorishConnectionError, NorishApiError
from .const import CONF_DEFAULT_STORE, CONF_DISH_LIST, CONF_PLAN_PREFIX, DOMAIN

_LOGGER = logging.getLogger(__name__)


class NorishConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return NorishOptionsFlow()

    async def _validate(self, url: str, api_key: str) -> str | None:
        api = NorishApi(async_get_clientsession(self.hass), url, api_key)
        try:
            await api.validate()
        except NorishAuthError:
            return "invalid_auth"
        except NorishConnectionError:
            return "cannot_connect"
        except NorishApiError:
            _LOGGER.exception("Unexpected Norish answer")
            return "unknown"
        return None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = user_input[CONF_URL].strip().rstrip("/")
            await self.async_set_unique_id(url.lower())
            self._abort_if_unique_id_configured()
            error = await self._validate(url, user_input[CONF_API_KEY])
            if error:
                errors["base"] = error
            else:
                return self.async_create_entry(
                    title="Norish",
                    data={CONF_URL: url, CONF_API_KEY: user_input[CONF_API_KEY]},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_URL): str, vol.Required(CONF_API_KEY): str}
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            error = await self._validate(entry.data[CONF_URL], user_input[CONF_API_KEY])
            if error:
                errors["base"] = error
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_API_KEY: user_input[CONF_API_KEY]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_API_KEY): str}),
            errors=errors,
        )


class NorishOptionsFlow(OptionsFlow):
    """Optional bridge to an existing kitchen dashboard."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_PLAN_PREFIX: (user_input.get(CONF_PLAN_PREFIX) or "").strip(),
                    CONF_DISH_LIST: user_input.get(CONF_DISH_LIST) or "",
                    CONF_DEFAULT_STORE: "" if user_input.get(CONF_DEFAULT_STORE) in (None, "-") else user_input[CONF_DEFAULT_STORE],
                }
            )
        opts = self.config_entry.options
        stores: list[dict[str, Any]] = []
        data = getattr(self.config_entry, "runtime_data", None)
        if data is not None:
            try:
                stores = await data.api.get_stores()
            except NorishApiError:
                stores = []
        store_opts = [selector.SelectOptionDict(value="-", label="Kein Laden")] + [
            selector.SelectOptionDict(value=str(s["id"]), label=str(s.get("name") or s["id"]))
            for s in stores
            if s.get("id")
        ]
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_DEFAULT_STORE,
                    default=opts.get(CONF_DEFAULT_STORE) or "-",
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=store_opts, mode=selector.SelectSelectorMode.DROPDOWN)
                ),
                vol.Optional(
                    CONF_PLAN_PREFIX,
                    description={"suggested_value": opts.get(CONF_PLAN_PREFIX, "")},
                ): str,
                vol.Optional(
                    CONF_DISH_LIST,
                    description={"suggested_value": opts.get(CONF_DISH_LIST) or None},
                ): selector.EntitySelector(selector.EntitySelectorConfig(domain="todo")),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
