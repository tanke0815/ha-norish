"""Bridge to an existing kitchen dashboard.

Keeps two kinds of Home Assistant helpers in step with Norish, so a dashboard
built on them keeps working unchanged:

* Plan helpers ``input_text.<prefix>0`` … ``<prefix>6`` (index = weekday,
  0 = Sunday), value ``YYYY-MM-DD|Name``, for the next seven days. Synced both
  ways with the day's main meal in Norish. A name that matches a recipe is
  planned as that recipe (Dinner), anything else as a note.
* A dish to-do list whose items carry JSON in their description. Every Norish
  recipe gets an item; ``n`` holds the recipe id, ``i`` an image URL if none is
  set yet. Items without ``n`` (own dishes) are never touched.
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
import json
import logging
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import NorishApiError
from .const import DOMAIN, IMAGE_URL
from .coordinator import item_name, main_meal

_LOGGER = logging.getLogger(__name__)
STORE_VERSION = 1


def js_weekday(day: date) -> int:
    """JavaScript getDay(): 0 = Sunday."""
    return (day.weekday() + 1) % 7


class KitchenBridge:
    def __init__(self, hass: HomeAssistant, entry_id: str, data: Any, prefix: str, dish_list: str) -> None:
        self.hass = hass
        self.data = data
        self.prefix = prefix.strip()
        self.dish_list = dish_list.strip()
        self._store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, f"{DOMAIN}.bridge.{entry_id}")
        self._synced: dict[str, str] = {}
        self._own: dict[str, str] = {}
        self._lock = asyncio.Lock()
        self._unsubs: list[Any] = []
        self._dish_running = False
        self._dish_ids: dict[str, str] = {}
        self._started = False

    # -- setup ---------------------------------------------------------------

    def helper(self, day: date) -> str:
        return f"input_text.{self.prefix}{js_weekday(day)}"

    async def async_start(self) -> None:
        stored = await self._store.async_load()
        self._synced = (stored or {}).get("synced", {})
        if self.prefix:
            helpers = [f"input_text.{self.prefix}{i}" for i in range(7)]
            self._unsubs.append(
                async_track_state_change_event(self.hass, helpers, self._on_state)
            )
            self._unsubs.append(self.data.plan.async_add_listener(self._on_plan))
        if self.dish_list:
            self._unsubs.append(self.data.recipes.async_add_listener(self._on_recipes))

        @callback
        def _started(_hass: HomeAssistant) -> None:
            self._started = True
            if self.prefix:
                self.hass.async_create_task(self._reconcile_all("norish"))
            if self.dish_list:
                self.hass.async_create_task(self._sync_dishes())

        self._unsubs.append(async_at_started(self.hass, _started))

    def stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()

    # -- plan ----------------------------------------------------------------

    @callback
    def _on_plan(self) -> None:
        if not self._started:
            return
        self.hass.async_create_task(self._reconcile_all("norish"))

    @callback
    def _on_state(self, event: Event) -> None:
        eid = event.data["entity_id"]
        new = event.data.get("new_state")
        if new is None:
            return
        if not self._started:
            return
        if self._own.get(eid) == new.state:
            self._own.pop(eid, None)
            return
        self.hass.async_create_task(self._reconcile_all("ha"))

    def _helper_name(self, day: date) -> str:
        state = self.hass.states.get(self.helper(day))
        value = state.state if state else ""
        if value and "|" in value and value[:10] == day.isoformat():
            return value[11:].strip()
        return ""

    def _norish_item(self, day: date) -> dict[str, Any] | None:
        plan = self.data.plan.data
        return main_meal(plan.for_day(day)) if plan else None

    def _recipe_id_for(self, name: str) -> str | None:
        key = name.strip().lower()
        for rec in self.data.recipes.data or []:
            if rec["name"].lower() == key:
                return rec["id"]
        return self._dish_ids.get(key)

    async def _reconcile_all(self, source: str) -> None:
        if self.data.plan.data is None:
            return
        for i in range(7):
            st = self.hass.states.get(f"input_text.{self.prefix}{i}")
            if st is None or st.state in ("unknown", "unavailable"):
                return  # helpers not ready: never read that as "cleared"
        async with self._lock:
            today = dt_util.now().date()
            changed_norish = False
            for offset in range(7):
                day = today + timedelta(days=offset)
                try:
                    changed_norish |= await self._reconcile(day, source)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("Plan für %s nicht abgeglichen: %s", day, err)
            # forget days that left the window
            keep = {(today + timedelta(days=o)).isoformat() for o in range(7)}
            self._synced = {k: v for k, v in self._synced.items() if k in keep}
            await self._store.async_save({"synced": self._synced})
            if changed_norish:
                # fresh data before anyone compares again
                await self.data.plan.async_refresh()

    async def _reconcile(self, day: date, source: str) -> bool:
        """Returns True when Norish was changed."""
        key = day.isoformat()
        ha = self._helper_name(day)
        item = self._norish_item(day)
        no = item_name(item) if item else ""
        last = self._synced.get(key)
        if ha == no:
            self._synced[key] = ha
            return False
        if last is None:
            # first time we see this day: Norish wins if it has something
            ha_changed, no_changed = not no, bool(no)
        else:
            ha_changed, no_changed = ha != last, no != last
        if ha_changed and no_changed:
            ha_changed, no_changed = source == "ha", source != "ha"
        if no_changed:
            await self._write_helper(day, no)
            self._synced[key] = no
            return False
        # Home Assistant changed: replace the main meal in Norish
        if item and item.get("id"):
            await self.data.api.delete_planned(item["id"], item.get("version", 0))
        if ha:
            rid = self._recipe_id_for(ha)
            await self.data.api.plan_meal(day, "Dinner", recipe_id=rid, title=None if rid else ha)
        self._synced[key] = ha
        return True

    async def _write_helper(self, day: date, name: str) -> None:
        eid = self.helper(day)
        value = f"{day.isoformat()}|{name}"[:100] if name else ""
        state = self.hass.states.get(eid)
        if state is None or state.state == value:
            return
        # an old date in this weekday slot counts as empty, leave it if nothing new
        if not name and not (state.state[:10] == day.isoformat()):
            return
        self._own[eid] = value
        await self.hass.services.async_call(
            "input_text", "set_value", {"entity_id": eid, "value": value}, blocking=True
        )

    # -- dish list -----------------------------------------------------------

    @callback
    def _on_recipes(self) -> None:
        if not self._started:
            return
        self.hass.async_create_task(self._sync_dishes())

    async def _sync_dishes(self) -> None:
        recipes = self.data.recipes.data
        if not recipes or self._dish_running or not self.hass.states.get(self.dish_list):
            return
        self._dish_running = True
        try:
            resp = await self.hass.services.async_call(
                "todo", "get_items", {"entity_id": self.dish_list}, blocking=True, return_response=True
            )
            items = (resp or {}).get(self.dish_list, {}).get("items", [])
            parsed = []
            for it in items:
                try:
                    meta = json.loads(it.get("description") or "{}")
                except ValueError:
                    meta = {}
                if not isinstance(meta, dict):
                    meta = {}
                parsed.append((it, meta))
            by_id = {m["n"]: (it, m) for it, m in parsed if m.get("n")}
            by_name = {it["summary"].strip().lower(): (it, m) for it, m in parsed if not m.get("n")}
            self._dish_ids = {it["summary"].strip().lower(): m["n"] for it, m in parsed if m.get("n")}
            ids = set()
            key = self.data.image_key
            for rec in recipes:
                rid = rec["id"]
                ids.add(rid)
                img = f"{IMAGE_URL.format(rid)}?k={key}" if rec.get("image") else None
                if rid in by_id:
                    it, meta = by_id[rid]
                    if not meta.get("i") and img:
                        meta["i"] = img
                        await self._update(it, meta)
                    continue
                hit = by_name.get(rec["name"].lower())
                if hit:
                    it, meta = hit
                    meta["n"] = rid
                    if not meta.get("i") and img:
                        meta["i"] = img
                    await self._update(it, meta)
                    self._dish_ids[it["summary"].strip().lower()] = rid
                    continue
                meta = {"s": 0, "n": rid}
                if img:
                    meta["i"] = img
                await self.hass.services.async_call(
                    "todo", "add_item",
                    {"entity_id": self.dish_list, "item": rec["name"], "description": json.dumps(meta)},
                    blocking=True,
                )
                self._dish_ids[rec["name"].lower()] = rid
            # recipes deleted in Norish leave the list
            for rid, (it, _meta) in by_id.items():
                if rid not in ids:
                    await self.hass.services.async_call(
                        "todo", "remove_item", {"entity_id": self.dish_list, "item": it["uid"]}, blocking=True
                    )
        except Exception:  # noqa: BLE001 - never break the integration over the list
            _LOGGER.exception("Gerichteliste nicht abgeglichen")
        finally:
            self._dish_running = False

    async def _update(self, item: dict[str, Any], meta: dict[str, Any]) -> None:
        await self.hass.services.async_call(
            "todo", "update_item",
            {"entity_id": self.dish_list, "item": item["uid"], "description": json.dumps(meta)},
            blocking=True,
        )
