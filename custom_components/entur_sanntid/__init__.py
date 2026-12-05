"""Entur real-time departures for Home Assistant."""
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import Platform
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .api import Entur
from .const import DOMAIN, VERSION
from .coordinator import Coordinator

PLATFORMS = [Platform.SENSOR, Platform.BUTTON]


def get_client(hass):
    if DOMAIN not in hass.data:
        hass.data[DOMAIN] = Entur(async_get_clientsession(hass))
    return hass.data[DOMAIN]


async def async_setup(hass, config):
    url = "/api/entur_sanntid/card.js"
    await hass.http.async_register_static_paths([
        StaticPathConfig(url, str(Path(__file__).with_name("card.js")), False),
    ])
    add_extra_js_url(hass, f"{url}?v={VERSION}")
    return True


async def async_setup_entry(hass, entry):
    entry.runtime_data = Coordinator(hass, entry, get_client(hass))
    await entry.runtime_data.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass, entry):
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_remove()
