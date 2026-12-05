"""Entur Journey Planner and stop search."""
import asyncio
import json
from datetime import UTC, datetime, timedelta
from time import monotonic

from aiohttp import ClientError, ClientTimeout

BASE = "https://api.entur.io"
HEADERS = {"ET-Client-Name": "trondtorsoe-entur-sanntid-ha"}
FIELDS = """
  date stopPositionInPattern forBoarding cancellation notExpectedArrival
  notExpectedDeparture realtime aimedArrivalTime expectedArrivalTime expectedDepartureTime
  quay { id name  }
  serviceJourney { id directionType line { id name publicCode transportMode } }
  destinationDisplay { frontText }
"""
QUERY = """
query NextCalls($id: String!, $filters: [EstimatedCallFilterInput!]!,
                $start: DateTime, $seconds: Int!, $perLine: Int) {
  stopPlace(id: $id) {
    name
    estimatedCalls(startTime: $start, timeRange: $seconds, numberOfDepartures: 500,
      numberOfDeparturesPerLineAndDestinationDisplay: $perLine, filters: $filters) {
      %s
    }
  }
}
""" % FIELDS
TRIP = """
query Trip($id: String!, $date: Date!) {
  serviceJourney(id: $id) {
    estimatedCalls(date: $date) {
      stopPositionInPattern cancellation notExpectedArrival realtime aimedArrivalTime
      expectedArrivalTime actualArrivalTime actualDepartureTime
      quay { name stopPlace { name } }
    }
  }
}
"""


VEHICLES = """
query Position($id: String!, $date: String!) {
  vehicles(serviceJourneyId: $id, date: $date) {
    serviceJourney { id }
    lastUpdated
    location { latitude longitude }
  }
}
"""


class EnturError(Exception):
    """Entur could not provide data."""


class Entur:
    """Share the HTTP session and respect API backoff across entries."""

    def __init__(self, session):
        self.session = session
        self.retry_at = 0
        self.lock = asyncio.Lock()

    async def request(self, path, *, params=None, payload=None):
        async with self.lock:
            if monotonic() < self.retry_at:
                raise EnturError("Entur rate limit")
            try:
                async with self.session.request(
                    "POST" if payload else "GET", BASE + path,
                    params=params, json=payload, headers=HEADERS,
                    timeout=ClientTimeout(total=12),
                ) as response:
                    if response.status == 429:
                        retry = response.headers.get("Retry-After", "")
                        self.retry_at = monotonic() + (int(retry) if retry.isdecimal() else 60)
                    response.raise_for_status()
                    return await response.json()
            except (ClientError, TimeoutError, ValueError) as err:
                raise EnturError(str(err)) from err

    async def graphql(self, query, variables, *, path="/journey-planner/v3/graphql"):
        result = await self.request(path,
                                    payload={"query": query, "variables": variables})
        if result.get("errors") or not result.get("data"):
            raise EnturError(str(result.get("errors", "Empty response")))
        return result["data"]

    async def search(self, name):
        result = await self.request("/geocoder/v1/autocomplete", params={
            "text": name, "layers": "venue", "size": 20,
        })
        return {
            p["id"]: p["label"]
            for feature in result.get("features", [])
            if (p := feature["properties"])["id"].startswith("NSR:StopPlace:")
        }

    async def configuration_calls(self, stop):
        # Query each day explicitly so rare departures are available in setup.
        start = datetime.now(UTC)
        calls = []
        for day in range(7):
            calls.extend(await self.calls(
                stop, start=start + timedelta(days=day), seconds=86400,
            ))
        return calls

    async def calls(self, stop, lines=(), *, start=None, seconds=604800):
        select = {"transportModes": [{"transportMode": "bus"}, {"transportMode": "rail"}]}
        if lines:
            select["lines"] = sorted(set(lines))
        result = await self.graphql(QUERY, {
            "id": stop,
            "filters": [{"select": [select]}],
            "start": start.isoformat() if start is not None else None,
            "seconds": seconds,
            "perLine": None if lines else 8,
        })
        if result["stopPlace"] is None:
            raise EnturError("Unknown stop")
        return [call for call in result["stopPlace"]["estimatedCalls"]
                if call["forBoarding"] and not call["cancellation"]
                and not call["notExpectedArrival"] and not call["notExpectedDeparture"]]

    async def position(self, call):
        journey_id = call["serviceJourney"]["id"]
        result = await self.graphql(VEHICLES, {
            "id": journey_id, "date": call["date"],
        }, path="/realtime/v2/vehicles/graphql")
        positions = []
        for vehicle in result["vehicles"]:
            location = vehicle["location"]
            reported = vehicle["lastUpdated"]
            if (vehicle.get("serviceJourney") or {}).get("id") != journey_id or not location or not reported:
                continue
            lat, lon = location["latitude"], location["longitude"]
            if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180:
                positions.append((timestamp(reported), lat, lon))
        return max(positions, default=None)

    async def previous(self, call):
        result = await self.graphql(TRIP, {
            "id": call["serviceJourney"]["id"], "date": call["date"],
        })
        trip = result.get("serviceJourney")
        if not trip or not trip["estimatedCalls"]:
            return None
        pos = call["stopPositionInPattern"]
        return [previous_stop(row) for row in sorted(
            trip["estimatedCalls"], key=lambda row: row["stopPositionInPattern"]
        ) if row["stopPositionInPattern"] < pos and not row["cancellation"]
                and not row["notExpectedArrival"]]


def timestamp(value):
    return datetime.fromisoformat(value)


def delay_minutes(expected, planned):
    return round((timestamp(expected) - timestamp(planned)).total_seconds() / 60, 1)


def previous_stop(row):
    actual = row["actualArrivalTime"]
    time = actual or row["expectedArrivalTime"]
    quay = row["quay"]
    return {
        "name": (quay["stopPlace"] or quay)["name"],
        "time": time,
        "actual": bool(actual),
        "passed_at": actual or row["actualDepartureTime"],
        "delay": delay_minutes(time, row["aimedArrivalTime"])
        if actual or row["realtime"] else None,
    }


def connection(call):
    journey = call["serviceJourney"]
    return [
        journey["line"]["id"],
        journey["directionType"] or "",
        (call["destinationDisplay"] or {}).get("frontText") or "",
    ]


def upcoming_calls(calls, connections, now=None):
    """Return upcoming calls in arrival order, one per vehicle journey."""
    now = now or datetime.now(UTC)
    arrivals = sorted(
        (call for call in calls if connection(call) in connections
         and timestamp(call["expectedArrivalTime"]) >= now),
        key=lambda call: timestamp(call["expectedArrivalTime"]),
    )
    distinct = {}
    for call in arrivals:
        journey = (call["date"], call["serviceJourney"]["id"])
        distinct.setdefault(journey, call)
    return list(distinct.values())


def stops_remaining(previous, now):
    """Return a count including the selected stop, and whether it is estimated."""
    if previous is None:
        return None, None
    for remaining, stop in enumerate(reversed(previous), start=1):
        if (passed := stop["passed_at"]) and timestamp(passed) <= now:
            return remaining, False
    for remaining, stop in enumerate(reversed(previous), start=1):
        if timestamp(stop["time"]) <= now:
            return remaining, True
    return len(previous) + 1, True


def calls_in_window(upcoming, now, minutes):
    """Include every arrival in the window or the first one as a fallback."""
    cutoff = now + timedelta(minutes=minutes)
    return [call for call in upcoming
            if timestamp(call["expectedArrivalTime"]) <= cutoff] or upcoming[:1]


def display_direction(call, config):
    key = json.dumps(connection(call))
    return config.get("display_directions", {}).get(key) or (call["destinationDisplay"] or {}).get("frontText")


def group_first_arrivals(upcoming):
    """Split sorted calls at 100 seconds from the first arrival."""
    cutoff = timestamp(upcoming[0]["expectedArrivalTime"]) + timedelta(seconds=100)
    split = next(
        (i for i, call in enumerate(upcoming) if timestamp(call["expectedArrivalTime"]) >= cutoff),
        len(upcoming),
    )
    return upcoming[:split], upcoming[split:]
