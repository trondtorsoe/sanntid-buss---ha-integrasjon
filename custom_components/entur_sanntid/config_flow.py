"""Set up and edit departures from the Home Assistant UI."""
import json

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.selector import (
    EntitySelector, EntitySelectorConfig, SelectOptionDict,
    SelectSelector, SelectSelectorConfig, SelectSelectorMode,
)

from . import get_client
from .api import EnturError, connection
from .const import DEFAULT_WINDOW_MINUTES, DOMAIN


def select(options, multiple=False):
    return SelectSelector(SelectSelectorConfig(
        options=[SelectOptionDict(value=key, label=label) for key, label in options.items()],
        multiple=multiple, mode=SelectSelectorMode.DROPDOWN,
    ))


class EnturConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Select a stop, connections and optional speech targets."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        return await self.async_step_search(user_input)

    async def async_step_reconfigure(self, user_input=None):
        return await self.async_step_search(user_input)

    async def async_step_search(self, user_input=None):
        errors = {}
        if user_input:
            try:
                self.stops = await get_client(self.hass).search(user_input["search"].strip())
            except EnturError:
                errors["base"] = "cannot_connect"
            else:
                if self.stops:
                    return await self.async_step_stop()
                errors["base"] = "no_stops"
        initial = (self._get_reconfigure_entry().data["stop_name"]
                   if self.source == config_entries.SOURCE_RECONFIGURE else "")
        return self.async_show_form(step_id="search", errors=errors, data_schema=vol.Schema({
            vol.Required("search", default=(user_input or {}).get("search", initial)): str,
        }))

    async def async_step_stop(self, user_input=None):
        errors = {}
        if user_input:
            self.stop_id = user_input["stop"]
            try:
                calls = await get_client(self.hass).configuration_calls(self.stop_id)
            except EnturError:
                errors["base"] = "cannot_connect"
            else:
                self.connections = {}
                for call in calls:
                    line = call["serviceJourney"]["line"]
                    key = connection(call)
                    mode = "Tog" if line["transportMode"] == "rail" else "Buss"
                    label = f"{mode} {line['publicCode'] or line['name']} → {key[2] or call['quay']['name']}"
                    self.connections[json.dumps(key)] = label
                if self.connections:
                    return await self.async_step_connections()
                errors["base"] = "no_connections"
        return self.async_show_form(step_id="stop", errors=errors, data_schema=vol.Schema({
            vol.Required("stop", default=(user_input or {}).get("stop", next(iter(self.stops)))): select(self.stops),
        }))

    async def async_step_connections(self, user_input=None):
        errors = {}
        reconfigure = self.source == config_entries.SOURCE_RECONFIGURE
        old = self._get_reconfigure_entry().data if reconfigure else {}
        if user_input:
            keys = sorted(set(user_input["connections"]))
            tts = user_input.get("tts")
            player = user_input.get("player")
            if not keys:
                errors["base"] = "no_connections"
            elif bool(tts) != bool(player):
                errors["base"] = "speech_pair"
            else:
                stop_name = self.stops[self.stop_id]
                title = user_input.get("name", "").strip() or stop_name
                uid = f"{self.stop_id}:{json.dumps(keys)}"
                if any(entry.unique_id == uid and (
                    not reconfigure or entry.entry_id != self._get_reconfigure_entry().entry_id
                ) for entry in self._async_current_entries()):
                    errors["base"] = "duplicate"
                else:
                    data = {
                        "stop": self.stop_id, "stop_name": stop_name,
                        "connections": [json.loads(key) for key in keys],
                        "tts": tts, "player": player,
                        "window_minutes": user_input.get("window_minutes", DEFAULT_WINDOW_MINUTES),
                    }
                    self.pending_entry = (title, uid, data)
                    self.direction_keys = iter(keys)
                    self.original_directions = (
                        old.get("display_directions", {}) if old.get("stop") == self.stop_id else {}
                    )
                    self.directions = {}
                    self.direction_key = next(self.direction_keys, None)
                    return await self.async_step_display_direction()

        old_keys = [json.dumps(key) for key in old.get("connections", [])
                    if json.dumps(key) in self.connections]
        schema = {
            vol.Required("connections", default=(user_input or {}).get("connections", old_keys)):
                select(dict(sorted(self.connections.items(), key=lambda pair: pair[1])), multiple=True),
            vol.Required("window_minutes", default=(user_input or {}).get(
                "window_minutes", old.get("window_minutes", DEFAULT_WINDOW_MINUTES)
            )): vol.All(vol.Coerce(int), vol.Range(min=1, max=1440)),
            vol.Optional("name"): str,
            vol.Optional("tts"): EntitySelector(EntitySelectorConfig(domain="tts")),
            vol.Optional("player"): EntitySelector(EntitySelectorConfig(domain="media_player")),
        }
        suggested = user_input or {
            "name": self._get_reconfigure_entry().title if reconfigure else "",
            "tts": old.get("tts"), "player": old.get("player"),
        }
        return self.async_show_form(step_id="connections", errors=errors,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(schema), {key: value for key, value in suggested.items() if value is not None}
            ))


    async def async_step_display_direction(self, user_input=None):
        if user_input is not None:
            alias = user_input.get("direction", "").strip()
            if alias:
                self.directions[self.direction_key] = alias
            self.direction_key = next(self.direction_keys, None)

        key = self.direction_key
        if key is not None:
            return self.async_show_form(
                step_id="display_direction",
                description_placeholders={"connection": self.connections[key]},
                data_schema=vol.Schema({
                    vol.Optional("direction", default=self.original_directions.get(key, "")):
                        vol.All(str, vol.Length(max=80)),
                }),
            )

        title, uid, data = self.pending_entry
        data["display_directions"] = self.directions
        if self.source == config_entries.SOURCE_RECONFIGURE:
            return self.async_update_reload_and_abort(
                self._get_reconfigure_entry(), title=title, unique_id=uid, data=data,
            )
        await self.async_set_unique_id(uid)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=title, data=data)
