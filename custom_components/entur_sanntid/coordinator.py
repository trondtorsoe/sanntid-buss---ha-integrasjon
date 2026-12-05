"""Track an individual departure through successive predictions."""
from datetime import UTC, datetime, timedelta
import logging
from math import ceil
from time import monotonic
from zoneinfo import ZoneInfo

from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EnturError, calls_in_window, delay_minutes, display_direction, group_first_arrivals, stops_remaining, timestamp, upcoming_calls
from .const import DEFAULT_WINDOW_MINUTES, DOMAIN

_LOGGER = logging.getLogger(__name__)
OSLO = ZoneInfo("Europe/Oslo")


def refresh_interval(seconds_until, realtime):
    """Wake at a polling threshold if it comes before the next interval."""
    for threshold, interval in ((3600, 900), (1200, 300), (300, 60)):
        if seconds_until > threshold:
            return min(interval, max(5, ceil(seconds_until - threshold)))
    interval = 30 if realtime else 60
    return min(interval, max(5, ceil(seconds_until)))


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
            self.update_interval = timedelta(seconds=max(60, self.client.retry_at - monotonic()))
            await self.record(datetime.now(UTC))
            raise UpdateFailed(f"Entur: {err}") from err
        now = datetime.now(UTC)
        upcoming = upcoming_calls(calls, cfg["connections"], now)
        if not upcoming:
            self.update_interval = timedelta(minutes=15)
            await self.record(now)
            return {"message": f"Ingen kommende avganger funnet ved {stop_name}.",
                    "points": self.points, "updated": int(now.timestamp())}

        call = upcoming[0]
        first_group, later = group_first_arrivals(upcoming)
        following = later[0] if later else None
        window = cfg.get("window_minutes", DEFAULT_WINDOW_MINUTES)
        visible = calls_in_window(upcoming, now, window)
        trip = f"{call['date']}:{call['serviceJourney']['id']}:{call['stopPositionInPattern']}"
        aimed = call["aimedArrivalTime"]
        arrival = call["expectedArrivalTime"]
        arrival_at = timestamp(arrival)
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

        try:
            position = await self.client.position(call)
        except EnturError as err:
            _LOGGER.debug("Entur could not retrieve vehicle position: %s", err)
            position = None
        seconds_until = (arrival_at - datetime.now(UTC)).total_seconds()
        self.update_interval = timedelta(seconds=max(
            refresh_interval(seconds_until, call["realtime"]),
            self.client.retry_at - monotonic(),
        ))

        remaining, estimated = stops_remaining(previous, now)
        next_stop = None
        if remaining == 1:
            next_stop = stop_name
        elif remaining is not None:
            next_stop = previous[1 - remaining]["name"]
        line = call["serviceJourney"]["line"]
        number = line["publicCode"] or line["name"]
        destination = display_direction(call, cfg)
        last_passage = max(
            (passed for stop in previous or []
             if (raw := stop["passed_at"]) and (passed := timestamp(raw)) <= now),
            default=None,
        )
        minutes = max(0, ceil((arrival_at - now).total_seconds() / 60))
        message = "\n".join(
            departure_message(member, cfg, now)
            for member in sorted(first_group, key=lambda row: (
                timestamp(row["aimedArrivalTime"]), row["serviceJourney"]["id"]
            ))
        )
        if position:
            reported_at, latitude, longitude = position
            map_url = f"https://www.google.com/maps/search/?api=1&query={latitude},{longitude}"
        else:
            reported_at = map_url = None
        return {
            "trip": trip, "arrival": arrival_at,
            "position_reported": reported_at, "vehicle_map": map_url,
            "departure": timestamp(following["expectedArrivalTime"]) if following else None,
            "following": following, "delay": delay,
            "next_window_calls": calls_in_window(later, now, window),
            "window_calls": upcoming[:max(len(first_group), len(visible))],
            "stops_remaining": remaining, "stops_estimated": estimated,
            "vehicle_next_stop": next_stop,
            "entur_passage": last_passage,
            "message": message, "trend": trend, "previous": previous,
            "realtime": call["realtime"], "points": self.points, "minutes": minutes,
            "updated": int(now.timestamp()), "line": number, "destination": destination,
        }


def departure_message(call, config, now):
    line = call["serviceJourney"]["line"]
    number = line["publicCode"] or line["name"]
    mode = "Tog" if line["transportMode"] == "rail" else "Buss"
    destination = display_direction(call, config)
    arrival_at = timestamp(call["expectedArrivalTime"])
    delay = delay_minutes(call["expectedArrivalTime"], call["aimedArrivalTime"]) if call["realtime"] else None
    label = f"{mode} {number}" + (f" mot {destination}" if destination else "")
    local_arrival = arrival_at.astimezone(OSLO)
    day = local_arrival.strftime(" %d.%m.") if local_arrival.date() != now.astimezone(OSLO).date() else ""
    message = f"{label}{day} kl. {local_arrival:%H:%M}"
    if delay is None:
        message += " · rutetid"
    elif delay:
        amount = f"{abs(delay):g}".replace(".", ",")
        status = "forsinket" if delay > 0 else "tidlig"
        message += f" · {amount} min {status}"
    else:
        message += " · i rute"
    return message
