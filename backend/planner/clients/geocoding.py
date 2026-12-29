"""Place search with Photon (OpenStreetMap data)."""

from django.conf import settings
from django.core.cache import cache

from .http import fetch_json

COUNTRIES = {"US", "CA", "MX"}
_US_CENTRE = {"lat": 39.5, "lon": -98.35, "zoom": 4}


def search(query: str, limit: int = 6) -> list[dict]:
    key = "geocode:" + " ".join(query.lower().split()).encode().hex()[:200]
    if (hit := cache.get(key)) is not None:
        return hit
    data = fetch_json(
        "place search",
        "GET",
        f"{settings.PHOTON_URL}/api/",
        params={"q": query, "limit": 15, "lang": "en", **_US_CENTRE},
        timeout=10,
    )
    places, seen = [], set()
    for feature in (data or {}).get("features", []):
        properties = feature["properties"]
        label = _label(properties)
        if properties.get("countrycode") not in COUNTRIES or label in seen:
            continue
        seen.add(label)
        lon, lat = feature["geometry"]["coordinates"]
        places.append({"label": label, "lat": lat, "lon": lon})
    cache.set(key, places[:limit], 24 * 3600)
    return places[:limit]


def _label(p: dict) -> str:
    street = " ".join(filter(None, (p.get("housenumber"), p.get("street"))))
    parts = [p.get("name") or street]
    if p.get("name") and street:
        parts.append(street)
    parts += [p.get("city"), p.get("state")]
    if p.get("countrycode") != "US":
        parts.append(p.get("country"))
    return ", ".join(dict.fromkeys(filter(None, parts)))
