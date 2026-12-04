"""Arrival, departure, delay and speech text entities."""
from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import UnitOfTime
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import OSLO


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([EnturSensor(entry, key, name, device_class, unit)
                        for key, name, device_class, unit in (
        ("arrival", "Neste ankomst", SensorDeviceClass.TIMESTAMP, None),
        ("departure", "Neste avgang", SensorDeviceClass.TIMESTAMP, None),
        ("departure_clock", "Statusmelding neste tur", None, None),
        ("delay", "Forsinkelse", SensorDeviceClass.DURATION, UnitOfTime.MINUTES),
        ("trend", "Endring i forsinkelse", SensorDeviceClass.DURATION, UnitOfTime.MINUTES),
        ("message", "Statusmelding", None, None),
        ("stops_remaining", "Stopp igjen", None, "stopp"),
    )])


class EnturSensor(CoordinatorEntity, SensorEntity):
    """Expose data for dashboards and automations."""

    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({"historikk", "tidligere_stopp", "sist_oppdatert"})

    def __init__(self, entry, key, name, device_class, unit):
        super().__init__(entry.runtime_data)
        self.key = key
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_class = device_class
        self._attr_native_unit_of_measurement = unit
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)}, "name": entry.title,
            "manufacturer": "Entur", "entry_type": "service",
        }

    @property
    def native_value(self):
        if self.key == "departure_clock":
            data = self.coordinator.data
            if (call := data.get("following")) is None:
                return None
            departure = data["departure"].astimezone(OSLO)
            info = self.following_attributes(data)
            mode = "Tog" if call["serviceJourney"]["line"]["transportMode"] == "rail" else "Buss"
            direction = f" mot {info['retning']}" if info["retning"] else ""
            day = departure.strftime(" %d.%m.") if departure.date() != datetime.now(OSLO).date() else ""
            scheduled = " (rutetid)" if not info["sanntid"] else ""
            message = f"{mode} {info['linje']}{direction}{day} kl. {departure:%H:%M}{scheduled}"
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
                "ankomst_etter": data["departure"].isoformat() if data.get("departure") else None,
                "avgangen_etter": self.following_attributes(data),
            }
        if self.key in ("departure", "departure_clock"):
            return self.following_attributes(data)
        if self.key == "message":
            return {"melding": data["message"], "avgang_id": data.get("trip")}
        return {"avgang_id": data.get("trip")}

    @staticmethod
    def following_attributes(data):
        if (call := data.get("following")) is None:
            return {}
        journey = call["serviceJourney"]
        line = journey["line"]
        return {
            "avgang_id": f"{call['date']}:{journey['id']}:{call['stopPositionInPattern']}",
            "linje": line["publicCode"] or line["name"],
            "retning": (call["destinationDisplay"] or {}).get("frontText"),
            "sanntid": call["realtime"],
            "ankomst": data["departure"].isoformat(),
        }
