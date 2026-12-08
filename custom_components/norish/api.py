"""Small async client for the Norish HTTP API (/api/v1)."""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any
from urllib.parse import urljoin, urlparse

import aiohttp


class NorishApiError(Exception):
    """Generic API error."""


class NorishAuthError(NorishApiError):
    """API key missing or rejected."""


class NorishConnectionError(NorishApiError):
    """Norish could not be reached."""


def extract_list(data: Any, *keys: str) -> list[dict[str, Any]]:
    """Return the list inside a response, whatever it is wrapped in."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in keys:
            value = data.get(key)
            if isinstance(value, list):
                return value
        for value in data.values():
            if isinstance(value, list):
                return value
    return []


def extract_object(data: Any, key: str) -> dict[str, Any]:
    """Return an object that may be wrapped as {key: {...}}."""
    if isinstance(data, dict) and isinstance(data.get(key), dict):
        return data[key]
    return data if isinstance(data, dict) else {}


class NorishApi:
    """Talks to one Norish instance."""

    def __init__(self, session: aiohttp.ClientSession, url: str, api_key: str) -> None:
        self._session = session
        self.base_url = url.rstrip("/")
        self._api = f"{self.base_url}/api/v1"
        self._headers = {"x-api-key": api_key, "Accept": "application/json"}

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
    ) -> Any:
        url = f"{self._api}{path}"
        try:
            async with asyncio.timeout(30):
                async with self._session.request(
                    method, url, headers=self._headers, params=params, json=json
                ) as resp:
                    if resp.status in (401, 403):
                        raise NorishAuthError(f"{method} {path}: {resp.status}")
                    if resp.status == 429:
                        raise NorishApiError("Norish rate limit reached")
                    if resp.status >= 400:
                        text = await resp.text()
                        raise NorishApiError(
                            f"{method} {path}: {resp.status} {text[:300]}"
                        )
                    if resp.status == 204:
                        return None
                    return await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise NorishConnectionError(f"{method} {path}: {err}") from err

    # Health / validation -------------------------------------------------

    async def health(self) -> Any:
        return await self._request("GET", "/health/live")

    async def validate(self) -> None:
        """Check that Norish answers and the key is accepted."""
        await self.health()
        await self.get_stores()

    # Groceries -------------------------------------------------------------

    async def get_groceries(self) -> list[dict[str, Any]]:
        return extract_list(await self._request("GET", "/groceries"), "groceries", "items")

    async def add_grocery(
        self,
        name: str,
        amount: float | None = None,
        unit: str | None = None,
        store_id: str | None = None,
    ) -> list[dict[str, Any]]:
        body: dict[str, Any] = {"name": name, "amount": amount, "unit": unit}
        if store_id:
            body["storeId"] = store_id
        data = await self._request("POST", "/groceries", json=body)
        return extract_list(data, "groceries", "items")

    async def set_grocery_done(self, grocery_id: str, version: int, done: bool) -> Any:
        action = "done" if done else "undone"
        return await self._request(
            "PATCH", f"/groceries/{grocery_id}/{action}", json={"version": version}
        )

    async def delete_grocery(self, grocery_id: str, version: int) -> Any:
        return await self._request(
            "DELETE", f"/groceries/{grocery_id}", params={"version": version}
        )

    async def get_stores(self) -> list[dict[str, Any]]:
        return extract_list(await self._request("GET", "/stores"), "stores")

    # Planned recipes -------------------------------------------------------

    async def get_planned(self, start: date, end: date) -> list[dict[str, Any]]:
        data = await self._request(
            "GET",
            "/planned-recipes",
            params={"start": start.isoformat(), "end": end.isoformat(), "include": "notes"},
        )
        return extract_list(data, "plannedRecipes", "items", "planned")

    async def plan_meal(
        self,
        day: date,
        slot: str,
        recipe_id: str | None = None,
        title: str | None = None,
    ) -> Any:
        body: dict[str, Any] = {"date": day.isoformat(), "slot": slot}
        if recipe_id:
            body["recipeId"] = recipe_id
        else:
            body["title"] = title
        return await self._request("POST", "/planned-recipes", json=body)

    async def delete_planned(self, item_id: str, version: int) -> Any:
        return await self._request(
            "DELETE", f"/planned-recipes/{item_id}", params={"version": version}
        )

    # Recipes ---------------------------------------------------------------

    async def search_recipes(self) -> list[dict[str, Any]]:
        """All recipes (paged through the search endpoint)."""
        out: list[dict[str, Any]] = []
        cursor: Any = None
        for _ in range(20):
            body: dict[str, Any] = {"limit": 200}
            if cursor:
                body["cursor"] = cursor
            data = await self._request("POST", "/recipes/search", json=body)
            out.extend(extract_list(data, "recipes", "items"))
            cursor = data.get("nextCursor") if isinstance(data, dict) else None
            if not cursor:
                break
        return out

    async def get_recipe(self, recipe_id: str) -> dict[str, Any]:
        return extract_object(await self._request("GET", f"/recipes/{recipe_id}"), "recipe")

    async def import_recipe_text(self, text: str, force_ai: bool = False) -> Any:
        body: dict[str, Any] = {"text": text}
        if force_ai:
            body["forceAI"] = True
        return await self._request("POST", "/recipes/import/paste", json=body)

    async def import_recipe_url(self, url: str) -> Any:
        return await self._request("POST", "/recipes/import/url", json={"url": url})

    # Images ------------------------------------------------------------------

    def absolute_url(self, path: str | None) -> str | None:
        if not path:
            return None
        return urljoin(f"{self.base_url}/", path)

    async def fetch_image(self, url: str) -> tuple[bytes, str]:
        """Download an image; the key is only sent to the Norish host itself."""
        headers = {}
        if urlparse(url).netloc == urlparse(self.base_url).netloc:
            headers = {"x-api-key": self._headers["x-api-key"]}
        try:
            async with asyncio.timeout(30):
                async with self._session.get(url, headers=headers) as resp:
                    if resp.status >= 400:
                        raise NorishApiError(f"Image {url}: {resp.status}")
                    content_type = resp.headers.get("Content-Type", "image/jpeg")
                    return await resp.read(), content_type.split(";")[0]
        except (aiohttp.ClientError, TimeoutError) as err:
            raise NorishConnectionError(f"Image {url}: {err}") from err
