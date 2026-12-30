"""Addresses and map points through OpenStreetMap Nominatim: one request per second, with answers cached."""
import json
import time
from functools import lru_cache
from threading import Lock
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import cities

LOCK = Lock()
last_request = 0.0


@lru_cache(maxsize=2000)
def nominatim(path, query):
    global last_request
    with LOCK:
        time.sleep(max(0, last_request + 1 - time.monotonic()))
        last_request = time.monotonic()
        request = Request(f"https://nominatim.openstreetmap.org/{path}?{query}", headers={"User-Agent": "ParkTime/1.0"})
        with urlopen(request, timeout=8) as response:
            return json.load(response)


def find(street, city, lang):
    """The point of an address, or the centre of its city when the street is unknown."""
    try:
        rows = nominatim("search", urlencode({"format": "jsonv2", "limit": 1, "addressdetails": 1,
                                              "accept-language": lang, "q": f"{street}, {city}"}))
        if rows:
            return {"lat": float(rows[0]["lat"]), "lng": float(rows[0]["lon"]), "exact": True,
                    "address": rows[0].get("address", {})}
    except (OSError, ValueError):
        pass
    point = cities.locate(city)
    return {"lat": point[0], "lng": point[1], "exact": False, "address": {}} if point else None


def describe(lat, lng, zoom, lang):
    """The street, area and city at a point. Empty when the service is unavailable."""
    try:
        return nominatim("reverse", urlencode({"format": "jsonv2", "zoom": zoom, "accept-language": lang,
                                               "lat": lat, "lon": lng})).get("address", {})
    except (OSError, ValueError):
        return {}
