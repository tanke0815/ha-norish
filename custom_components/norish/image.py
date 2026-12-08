"""Picture of today's meal."""

from __future__ import annotations

import logging

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import NorishConfigEntry, NorishData
from .api import NorishApiError
from .coordinator import NorishPlanCoordinator
from .entity import norish_device

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NorishConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    data = entry.runtime_data
    async_add_entities(
        [
            NorishMealImage(hass, entry, data, 0, "meal_today_image"),
            NorishMealImage(hass, entry, data, 1, "meal_tomorrow_image"),
        ]
    )


class NorishMealImage(CoordinatorEntity[NorishPlanCoordinator], ImageEntity):
    """Fetched through the integration, so it works even if Norish needs a login."""

    _attr_has_entity_name = True

    def __init__(
        self,
        hass: HomeAssistant,
        entry: NorishConfigEntry,
        data: NorishData,
        offset: int,
        key: str,
    ) -> None:
        super().__init__(data.plan)
        ImageEntity.__init__(self, hass)
        self._api = data.api
        self._offset = offset
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = norish_device(entry, data.api.base_url)
        self._url: str | None = None
        self._bytes: bytes | None = None
        self._update_url()

    def _update_url(self) -> None:
        meal = self.coordinator.today_main(self._offset) or {}
        url = self._api.absolute_url(meal.get("recipeImage"))
        if url != self._url:
            self._url = url
            self._bytes = None
            self._attr_image_last_updated = dt_util.utcnow()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._update_url()
        super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        return super().available and self._url is not None

    async def async_image(self) -> bytes | None:
        if not self._url:
            return None
        if self._bytes is None:
            try:
                self._bytes, self._attr_content_type = await self._api.fetch_image(self._url)
            except NorishApiError as err:
                _LOGGER.warning("Norish image not loaded: %s", err)
                return None
        return self._bytes
