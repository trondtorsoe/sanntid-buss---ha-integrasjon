"""Track an individual departure through successive predictions."""
from datetime import UTC, datetime, timedelta
import logging
from math import ceil
from zoneinfo import ZoneInfo

from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EnturError, calls_in_window, delay_minutes, display_direction, stops_remaining, timestamp, upcoming_calls
from .const import DEFAULT_WINDOW_MINUTES, DOMAIN

_LOGGER = logging.getLogger(__name__)
OSLO = ZoneInfo("Europe/Oslo")


class Coordinator(DataUpdateCoordinator):
    """Refresh one saved stop and its chosen connections."""

    def __init__(self, hass, entry, client):
        super().__init__(hass, _LOGGER, config_entry=entry, name=entry.title,
                         update_interval=timedelta(seconds=60))
        self.client = client
        self.config = entry.data
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.points = []

    async def _async_setup(self):
        saved = await self.store.async_load()
        if saved and saved["selection"] == self.selection:
            self.points = saved["points"]

    @property
    def selection(self):
        return [self.config["stop"], self.config["connections"]]

    async def record(self, now, trip=None, delay=None):
        point = {"at": int(now.timestamp()), "trip": trip, "delay": delay}
        points = [p for p in self.points if p["at"] > point["at"] - 86400]
        if not points or any(points[-1][k] != point[k] for k in ("trip", "delay")):
            points.append(point)
        elif point["at"] - points[-1]["at"] >= 300:
            points.append(point)
        if points != self.points:
            self.points = points[-1500:]
            await self.store.async_save({"points": self.points, "selection": self.selection})

    async def _async_update_data(self):
        cfg = self.config
        stop_name = cfg["stop_name"].split(", ", 1)[0]
        lines = [key[0] for key in cfg["connections"]]
        try:
            calls = await self.client.calls(cfg["stop"], lines)
        except EnturError as err:
            await self.record(datetime.now(UTC))
            raise UpdateFailed(f"Entur: {err}") from err
        now = datetime.now(UTC)
        upcoming = upcoming_calls(calls, cfg["connections"], now)
        if not upcoming:
            await self.record(now)
            return {"message": f"Ingen kommende avganger funnet ved {stop_name}.",
                    "points": self.points, "updated": int(now.timestamp())}

        call = upcoming[0]
        # Departures in the same displayed minute share the first time slot.
        first_minute = timestamp(call["expectedArrivalTime"]).astimezone(UTC).replace(
            second=0, microsecond=0
        )
        next_minute = first_minute + timedelta(minutes=1)
        following = next(
            (candidate for candidate in upcoming[1:]
             if timestamp(candidate["expectedArrivalTime"]) >= next_minute),
            None,
        )
        trip = f"{call['date']}:{call['serviceJourney']['id']}:{call['stopPositionInPattern']}"
        aimed = call["aimedArrivalTime"]
        arrival = call["expectedArrivalTime"]
        delay = delay_minutes(arrival, aimed) if call["realtime"] else None
        await self.record(now, trip, delay)
        samples = []
        for point in reversed(self.points):
            if point["trip"] != trip or point["delay"] is None:
                break
            if point["at"] < now.timestamp() - 900:
                break
            samples.append(point["delay"])
        trend = round(delay - samples[-1], 1) if len(samples) > 1 else None
        try:
            previous = await self.client.previous(call)
        except EnturError as err:
            _LOGGER.debug("Entur could not retrieve earlier stops: %s", err)
            previous = None

        remaining, estimated = stops_remaining(previous, now)
        next_stop = None
        if remaining == 1:
            next_stop = stop_name
        elif remaining is not None:
            next_stop = previous[1 - remaining]["name"]
        line = call["serviceJourney"]["line"]
        number = line["publicCode"] or line["name"]
        mode = "Tog" if line["transportMode"] == "rail" else "Buss"
        destination = display_direction(call, cfg)
        last_passage = max(
            (passed for stop in previous or []
             if (raw := stop["passed_at"]) and (passed := timestamp(raw)) <= now),
            default=None,
        )
        label = f"{mode} {number}" + (f" mot {destination}" if destination else "")
        clock = timestamp(arrival).astimezone(OSLO).strftime("%H.%M")
        minutes = max(0, ceil((timestamp(arrival) - now).total_seconds() / 60))
        until = f"{minutes} minutt" + ("" if minutes == 1 else "er")
        if delay is None:
            message = (f"{label} skal etter rutetabellen komme til {stop_name} "
                       f"klokka {clock}. Sanntidsinformasjon mangler.")
        else:
            message = (f"{label} er ventet ved {stop_name} "
                       f"om {until}, klokka {clock}.")
            if delay:
                amount = f"{abs(delay):g}".replace(".", ",")
                unit = "minutt" if abs(delay) == 1 else "minutter"
                status = "forsinket" if delay > 0 else "foran rutetiden"
                message += f" Den er {amount} {unit} {status}."
            if trend and abs(trend) >= 1:
                amount = f"{abs(trend):g}".replace(".", ",")
                unit = "minutt" if abs(trend) == 1 else "minutter"
                change = "har tatt inn" if trend < 0 else "har tapt"
                message += f" Den {change} {amount} {unit}."
        return {
            "trip": trip, "arrival": timestamp(arrival),
            "departure": timestamp(following["expectedArrivalTime"]) if following else None,
            "following": following, "delay": delay,
            "next_window_calls": calls_in_window(
                upcoming[1:], now, cfg.get("window_minutes", DEFAULT_WINDOW_MINUTES)
            ),
            "window_calls": calls_in_window(
                upcoming, now, cfg.get("window_minutes", DEFAULT_WINDOW_MINUTES)
            ),
            "stops_remaining": remaining, "stops_estimated": estimated,
            "vehicle_next_stop": next_stop,
            "entur_passage": last_passage,
            "message": message, "trend": trend, "previous": previous,
            "realtime": call["realtime"], "points": self.points, "minutes": minutes,
            "updated": int(now.timestamp()), "line": number, "destination": destination,
        }
