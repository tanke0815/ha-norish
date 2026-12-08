"""Recipe pictures for dashboards.

Norish only serves images to logged-in users. This view fetches them with the
API key and hands them to the browser. It needs no Home Assistant login (an
<img> tag cannot send one); a random key in the URL keeps it private.
"""

from __future__ import annotations

import hmac
import logging
from typing import Any

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .api import NorishApiError
from .const import DOMAIN
from .coordinator import pick_image

_LOGGER = logging.getLogger(__name__)
MAX_CACHE = 80


class NorishImageView(HomeAssistantView):
    url = "/api/norish/image/{recipe_id}"
    name = "api:norish:image"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._cache: dict[str, tuple[bytes, str]] = {}

    def _entry_data(self, key: str) -> Any:
        for entry in self.hass.config_entries.async_loaded_entries(DOMAIN):
            secret = getattr(entry.runtime_data, "image_key", "")
            if secret and hmac.compare_digest(secret, key):
                return entry.runtime_data
        return None

    async def get(self, request: web.Request, recipe_id: str) -> web.Response:
        data = self._entry_data(request.query.get("k", ""))
        if data is None:
            return web.Response(status=403)
        cached = self._cache.get(recipe_id)
        if cached:
            return web.Response(
                body=cached[0],
                content_type=cached[1],
                headers={"Cache-Control": "private, max-age=86400"},
            )
        path = None
        for rec in data.recipes.data or []:
            if rec["id"] == recipe_id:
                path = rec.get("image")
                break
        try:
            if not path:
                path = pick_image(await data.api.get_recipe(recipe_id))
            if not path:
                return web.Response(status=404)
            body, ctype = await data.api.fetch_image(data.api.absolute_url(path))
        except NorishApiError as err:
            _LOGGER.debug("Image %s not loaded: %s", recipe_id, err)
            return web.Response(status=502)
        if not ctype.startswith("image/"):
            return web.Response(status=502)
        if len(self._cache) >= MAX_CACHE:
            self._cache.pop(next(iter(self._cache)))
        self._cache[recipe_id] = (body, ctype)
        return web.Response(
            body=body,
            content_type=ctype,
            headers={"Cache-Control": "private, max-age=86400"},
        )
