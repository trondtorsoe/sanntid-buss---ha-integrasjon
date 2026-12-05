"""Arrival, departure, delay and speech text entities."""
from datetime import UTC, datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import UnitOfTime
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import display_direction
from .const import DEFAULT_WINDOW_MINUTES, DOMAIN, VERSION
from .coordinator import OSLO


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([EnturSensor(entry, key, name, device_class, unit)
                        for key, name, device_class, unit in (
        ("arrival", "Neste ankomst", SensorDeviceClass.TIMESTAMP, None),
        ("departure", "Neste avgang", SensorDeviceClass.TIMESTAMP, None),
        ("departure_clock", "Statusmelding_next", None, None),
        ("delay", "Forsinkelse", SensorDeviceClass.DURATION, UnitOfTime.MINUTES),
        ("trend", "Forsinkelse - endring", SensorDeviceClass.DURATION, UnitOfTime.MINUTES),
        ("message", "Statusmelding", None, None),
        ("stops_remaining", "Stopp igjen", None, "stopp"),
        ("vehicle_next_stop", "Neste stopp for kjøretøyet", None, None),
        ("position_reported", "Posisjon rapportert", SensorDeviceClass.TIMESTAMP, None),
        ("vehicle_map", "Kartlenke for kjøretøyet", None, None),
        ("version", "Versjon", None, None),
        ("entur_fetched", "Hentet fra Entur", SensorDeviceClass.TIMESTAMP, None),
        ("entur_passage", "Foregående stopp passert", SensorDeviceClass.TIMESTAMP, None),
    )])


class EnturSensor(CoordinatorEntity, SensorEntity):
    """Expose data for dashboards and automations."""

    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({"historikk", "tidligere_stopp", "sist_oppdatert", "avganger"})

    def __init__(self, entry, key, name, device_class, unit):
        super().__init__(entry.runtime_data)
        self.key = key
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_class = device_class
        self._attr_native_unit_of_measurement = unit
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)}, "name": entry.title,
            "manufacturer": "Entur", "entry_type": "service", "sw_version": VERSION,
        }

    @property
    def native_value(self):
        if self.key == "version":
            return VERSION
        if self.key == "entur_fetched":
            return datetime.fromtimestamp(self.coordinator.data["updated"], UTC)
        if self.key == "departure_clock":
            rows = self.window_departures(self.coordinator.data, "next_window_calls")
            if not rows:
                return None
            message = " · ".join(row["melding"] for row in rows)
            return message if len(message) <= 255 else message[:254] + "…"
        value = self.coordinator.data.get(self.key)
        if self.key == "message" and value and len(value) > 255:
            return value[:254] + "…"
        return value

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data
        if self.key == "delay":
            return {
                "avgang_id": data.get("trip"),
                "sanntid": data.get("realtime", False),
                "minutter_til_ankomst": data.get("minutes"),
                "sist_oppdatert": data["updated"],
                "historikk": self.coordinator.points,
                "tidligere_stopp": data.get("previous"),
                "statusmelding": data["message"],
                "stopp_igjen": data.get("stops_remaining"),
                "stopp_igjen_anslag": data.get("stops_estimated"),
                "kartlenke": data.get("vehicle_map"),
                "posisjon_rapportert": data["position_reported"].isoformat() if data.get("position_reported") else None,
                "kjoretoy_neste_stopp": data.get("vehicle_next_stop"),
                "ankomst_etter": data["departure"].isoformat() if data.get("departure") else None,
                "avgangen_etter": self.following_attributes(data),
                **self.window_attributes(data),
            }
        if self.key == "departure_clock":
            attributes = self.window_attributes(data, "next_window_calls")
            rows = attributes["avganger"]
            return {**(rows[0] if rows else {}), **attributes}
        if self.key == "departure":
            return self.following_attributes(data)
        if self.key in ("stops_remaining", "vehicle_next_stop"):
            return {"avgang_id": data.get("trip"), "anslag": data.get("stops_estimated")}
        if self.key == "message":
            return {"melding": data["message"], "avgang_id": data.get("trip")}
        return {"avgang_id": data.get("trip")}

    def following_attributes(self, data):
        if (call := data.get("following")) is None:
            return {}
        return self.departure_attributes(call)

    def departure_attributes(self, call):
        journey = call["serviceJourney"]
        line = journey["line"]
        return {
            "avgang_id": f"{call['date']}:{journey['id']}:{call['stopPositionInPattern']}",
            "linje": line["publicCode"] or line["name"],
            "retning": display_direction(call, self.coordinator.config),
            "sanntid": call["realtime"],
            "ankomst": call["expectedArrivalTime"],
        }


    def window_attributes(self, data, key="window_calls"):
        return {
            "tidsvindu_minutter": self.coordinator.config.get(
                "window_minutes", DEFAULT_WINDOW_MINUTES
            ),
            "avganger": self.window_departures(data, key),
        }

    def window_departures(self, data, key):
        today = datetime.now(OSLO).date()
        rows = []
        for call in data.get(key, []):
            info = self.departure_attributes(call)
            departure = datetime.fromisoformat(info["ankomst"]).astimezone(OSLO)
            line = call["serviceJourney"]["line"]
            mode = "Tog" if line["transportMode"] == "rail" else "Buss"
            direction = f" mot {info['retning']}" if info["retning"] else ""
            day = departure.strftime(" %d.%m.") if departure.date() != today else ""
            scheduled = " (rutetid)" if not info["sanntid"] else ""
            info["melding"] = f"{mode} {info['linje']}{direction}{day} kl. {departure:%H:%M}{scheduled}"
            rows.append(info)
        return rows
