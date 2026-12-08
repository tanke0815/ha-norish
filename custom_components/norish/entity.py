"""Shared entity helpers."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN


def norish_device(entry: ConfigEntry, base_url: str) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="Norish",
        manufacturer="Norish",
        entry_type=DeviceEntryType.SERVICE,
        configuration_url=base_url,
    )
