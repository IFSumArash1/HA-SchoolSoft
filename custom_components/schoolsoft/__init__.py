"""The SchoolSoft (guardian) integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import SchoolSoftClient
from .const import CONF_BASE_URL, CONF_SCHOOL, DEFAULT_BASE_URL, DOMAIN
from .coordinator import SchoolSoftCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]

type SchoolSoftConfigEntry = ConfigEntry[SchoolSoftCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: SchoolSoftConfigEntry) -> bool:
    """Set up SchoolSoft from a config entry."""
    # A dedicated session so the cookie session stays isolated from HA's shared one.
    session = async_create_clientsession(hass)
    client = SchoolSoftClient(
        session,
        entry.data[CONF_SCHOOL],
        entry.data.get(CONF_BASE_URL, DEFAULT_BASE_URL),
    )
    coordinator = SchoolSoftCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SchoolSoftConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: SchoolSoftConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
