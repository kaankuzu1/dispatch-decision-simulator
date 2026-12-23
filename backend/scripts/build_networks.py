"""Build the Eindhoven route network the app ships with.

Real: street names and points (OpenStreetMap), driving times and road geometry
(OSRM). Synthetic: where the fulfilment centre and hubs are, which street points
are customers, and how many orders each truck carries.

    cd backend && uv run python -m scripts.build_networks

Uses the public OSRM demo server at one request per second. Point OSRM_URL at
your own OSRM server to rebuild without that dependency.
"""

from __future__ import annotations

import json
import math
import os
import random
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

from dispatchsim.routing import plain_problem, solve

OSRM = os.environ.get("OSRM_URL", "https://router.project-osrm.org").rstrip("/")
OVERPASS = "https://overpass-api.de/api/interpreter"
AGENT = {"User-Agent": "dispatch-decision-simulator/0.1"}
ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data" / "cache"
OUT = ROOT / "backend" / "dispatchsim" / "data" / "eindhoven.json"
SEED = 20261223
VAN_CAPACITY = 16
BLOCK = 48  # the public table service accepts 100 coordinates per request

CENTRE = {"name": "Fulfilment Centre Ekkersrijt", "lon": 5.4745, "lat": 51.5065}
HUBS = {
    "kapelbeemd": {"name": "Hub Kapelbeemd", "lon": 5.5085, "lat": 51.4735},
    "de-hurk": {"name": "Hub De Hurk", "lon": 5.4270, "lat": 51.4365},
    "geldrop": {"name": "Hub Geldrop", "lon": 5.5445, "lat": 51.4270},
}
TRUCKS = [
    ("T1", "de-hurk", 120), ("T2", "kapelbeemd", 96), ("T3", "geldrop", 108),
    ("T4", "de-hurk", 84), ("T5", "kapelbeemd", 112), ("T6", "geldrop", 90),
]
QUERY = """[out:json][timeout:90];
way["highway"~"^(residential|living_street)$"]["name"](51.385,5.36,51.51,5.58);
out tags geom;"""


def get(url: str, data: bytes | None = None, name: str | None = None) -> dict:
    path = CACHE / f"{name}.json" if name else None
    if path and path.exists():
        return json.loads(path.read_text())
    for attempt in range(4):
        time.sleep(1.1 * (attempt + 1))
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data, AGENT), timeout=120) as r:
                body = json.load(r)
            break
        except OSError:
            if attempt == 3:
                raise
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body))
    return body


def km(a: dict, b: dict) -> float:
    x = math.radians(b["lon"] - a["lon"]) * math.cos(math.radians(51.44))
    return 6371 * math.hypot(x, math.radians(b["lat"] - a["lat"]))


def street_points(count: int, hub_id: str, streets: list[dict], rng: random.Random) -> list[dict]:
    """Random points on residential streets, longer segments more often, near this hub."""
    segments, weights = [], []
    for way in streets:
        for a, b in zip(way["geometry"], way["geometry"][1:]):
            mid = {"lon": (a["lon"] + b["lon"]) / 2, "lat": (a["lat"] + b["lat"]) / 2}
            nearest = min(HUBS, key=lambda h: km(HUBS[h], mid))
            if nearest == hub_id and km(HUBS[hub_id], mid) < 5.5:
                segments.append((a, b, way["tags"]["name"]))
                weights.append(km(a, b))
    points = []
    for a, b, street in rng.choices(segments, weights, k=count):
        t = rng.random()
        points.append({
            "lon": round(a["lon"] + t * (b["lon"] - a["lon"]), 5),
            "lat": round(a["lat"] + t * (b["lat"] - a["lat"]), 5),
            "street": street,
        })
    return points


def path(points: list[dict]) -> str:
    return ";".join(f"{p['lon']:.5f},{p['lat']:.5f}" for p in points)


def matrix(points: list[dict], name: str) -> np.ndarray:
    n = len(points)
    out = np.zeros((n, n))
    blocks = [range(i, min(i + BLOCK, n)) for i in range(0, n, BLOCK)]
    for i, rows in enumerate(blocks):
        for j, cols in enumerate(blocks):
            chosen = [points[k] for k in (*rows, *cols)]
            query = urllib.parse.urlencode({
                "sources": ";".join(map(str, range(len(rows)))),
                "destinations": ";".join(map(str, range(len(rows), len(chosen)))),
            }, safe=";")
            body = get(f"{OSRM}/table/v1/driving/{path(chosen)}?{query}", name=f"{name}-table-{i}-{j}")
            out[np.ix_(rows, cols)] = np.array(body["durations"], dtype=float) / 60
    np.fill_diagonal(out, 0)
    return out


def legs(points: list[dict], name: str) -> list[dict]:
    """Driving minutes, distance and road geometry between consecutive points."""
    body = get(
        f"{OSRM}/route/v1/driving/{path(points)}?steps=true&geometries=geojson&overview=false",
        name=f"{name}-route",
    )
    out = []
    for leg in body["routes"][0]["legs"]:
        line: list[list[float]] = []
        for step in leg["steps"]:
            for lon, lat in step["geometry"]["coordinates"]:
                point = [round(lon, 5), round(lat, 5)]
                if not line or line[-1] != point:
                    line.append(point)
        out.append({
            "minutes": round(leg["duration"] / 60, 3), "km": round(leg["distance"] / 1000, 3),
            "line": line,
        })
    return out


def main() -> None:
    streets = get(OVERPASS, urllib.parse.urlencode({"data": QUERY}).encode(), "streets")["elements"]
    networks = []
    for t, (truck, hub_id, orders) in enumerate(TRUCKS):
        rng = random.Random(SEED + t)
        hub = HUBS[hub_id]
        customers = street_points(orders, hub_id, streets, rng)
        times = matrix([hub, *customers], truck)
        plan = solve(plain_problem(times, VAN_CAPACITY), seconds=15, seed=SEED)
        vans = []
        for v, route in enumerate(sorted(plan.routes, key=lambda r: -len(r))):
            stops = [customers[c - 1] for c in route]
            driven = legs([hub, *stops], f"{truck}-van{v}")
            vans.append({"stops": [s | {"leg": d} for s, d in zip(stops, driven)]})
        trip = legs([CENTRE, hub], f"{hub_id}-trip")[0]
        networks.append({
            "id": truck, "hub_id": hub_id, "hub": hub, "centre": CENTRE, "trip": trip, "vans": vans,
        })
        print(
            f"{truck} {hub['name']}: {orders} orders, {len(vans)} vans, "
            f"trip {trip['minutes']:.1f} min, driving {plan.cost:.0f} min"
        )
    OUT.write_text(json.dumps({
        "attribution": "Street data (c) OpenStreetMap contributors, ODbL. Travel times and geometry: OSRM.",
        "seed": SEED, "networks": networks,
    }, separators=(",", ":")))
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()
