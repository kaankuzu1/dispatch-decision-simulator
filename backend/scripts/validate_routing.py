"""Check the routing and delivery model against public data.

    cd backend && uv run python -m scripts.validate_routing

Downloads (once, to data/external, not committed):
- Solomon VRPTW instances, 84 KB, from SINTEF
- the 13-route sample of the Amazon Last Mile Routing Research Challenge, 5 MB,
  licensed CC BY-NC 4.0

This tests routes and deliveries. It says nothing about the waiting decision.
"""

from __future__ import annotations

import json
import math
import urllib.request
import zipfile
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np

from dispatchsim import des
from dispatchsim.model import Customer, Hub, Operation, Plan, Traffic, Van, fixed
from dispatchsim.routing import is_feasible, parse_solomon, plain_problem, route_cost, solve
from dispatchsim.sampling import Futures

ROOT = Path(__file__).resolve().parents[2]
EXTERNAL = ROOT / "data" / "external"
SOLOMON_URL = "https://www.sintef.no/globalassets/project/top/vrptw/solomon/solomon-100.zip"
AMAZON_URL = (
    "https://amazon-last-mile-challenges.s3.us-west-2.amazonaws.com/almrrc2021/almrrc2021-data-training/"
)
AMAZON_FILES = {
    "routes": "model_apply_inputs/new_route_data.json",
    "packages": "model_apply_inputs/new_package_data.json",
    "travel": "model_apply_inputs/new_travel_times.json",
    "sequences": "model_score_inputs/new_actual_sequences.json",
}
# Best known solutions listed by SINTEF: vehicles first, then distance.
BEST_KNOWN = {
    "c101": (10, 828.94), "c201": (3, 591.56), "r101": (19, 1650.80),
    "r201": (4, 1252.37), "rc101": (14, 1696.95), "rc201": (4, 1406.94),
}
SECONDS = 10


def fetch(url: str, path: Path) -> Path:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=120) as r:
            path.write_bytes(r.read())
    return path


def solomon(job: tuple[str, str]) -> dict:
    name, text = job
    problem = parse_solomon(text)
    result = solve(problem, SECONDS, seed=1, vehicle_cost=1000)
    assert all(is_feasible(problem, r) for r in result.routes)
    assert sorted(c for r in result.routes for c in r) == list(range(1, len(problem.cost)))
    vehicles, distance = BEST_KNOWN[name]
    return {
        "instance": name.upper(), "vehicles": len(result.routes), "distance": round(result.cost, 2),
        "best_vehicles": vehicles, "best_distance": distance,
        "gap": round(result.cost / distance - 1, 4),
    }


def seconds_of(stop_packages: dict) -> float:
    return sum(p["planned_service_time_seconds"] for p in stop_packages.values())


def amazon(job: tuple[str, dict, dict, dict, dict]) -> dict:
    route_id, route, packages, travel, sequence = job
    names = sorted(sequence, key=sequence.get)
    depot = next(k for k, s in route["stops"].items() if s["type"] == "Station")
    names = [depot, *(n for n in names if n != depot)]
    minutes = np.array([[travel[a][b] / 60 for b in names] for a in names])
    driven = list(range(1, len(names)))
    ours = solve(plain_problem(minutes, len(names)), SECONDS, seed=1, vehicle_cost=1e6)
    assert len(ours.routes) == 1

    # Replay the driver's own sequence through the delivery model.
    service = [seconds_of(packages[n]) / 60 for n in names]
    start = datetime.fromisoformat(f"{route['date_YYYY_MM_DD']} {route['departure_time_utc']}")
    windows = {}
    for i, n in enumerate(names):
        ends = [p["time_window"]["end_time_utc"] for p in packages[n].values()]
        ends = [e for e in ends if isinstance(e, str)]
        if ends:
            windows[i] = min((datetime.fromisoformat(e) - start).total_seconds() / 60 for e in ends)
    legs = zip([0, *driven], driven)
    stops = tuple(
        Customer(str(i), str(i), minutes[a][i], -1e9, windows.get(i, math.inf)) for a, i in legs
    )
    op = Operation(
        route_id, route_id, 0, len(stops), (), (Van("van", 0, stops),), Hub("station", fixed(0)),
        trip=fixed(0), traffic=Traffic(fixed(0), 0, fixed(1), rush_height=0),
    )
    zero = np.zeros(1)
    future = Futures(
        np.zeros((1, 0)), zero, zero, zero, zero, np.ones((1, 1, len(stops))),
        np.array([[[service[i] for i in driven]]]),
    )
    delivered = des.run(op, future, Plan.leave_now()).delivered
    by_hand = route_cost(minutes, driven) - minutes[driven[-1]][0] + sum(service[1:])
    assert abs(delivered[str(driven[-1])] - by_hand) < 1e-6
    met = [delivered[str(i)] <= end + 1e-9 for i, end in windows.items() if i]
    return {
        "route": route_id[:16], "stops": len(stops),
        "driver_minutes": round(route_cost(minutes, driven), 1), "our_minutes": round(ours.cost, 1),
        "windows": len(met), "windows_met": int(sum(met)),
        "service_minutes": [round(s, 3) for s in service[1:]],
    }


def main() -> None:
    archive = zipfile.ZipFile(fetch(SOLOMON_URL, EXTERNAL / "solomon-100.zip"))
    texts = {Path(n).stem.lower(): n for n in archive.namelist() if n.endswith(".txt")}
    data = {
        k: json.loads(fetch(AMAZON_URL + f, EXTERNAL / "amazon" / Path(f).name).read_text())
        for k, f in AMAZON_FILES.items()
    }
    with ProcessPoolExecutor(4) as pool:
        a = pool.map(solomon, [(n, archive.read(texts[n]).decode()) for n in BEST_KNOWN])
        b = pool.map(amazon, [
            (r, data["routes"][r], data["packages"][r], data["travel"][r], data["sequences"][r]["actual"])
            for r in data["routes"]
        ])
        solved, routes = list(a), list(b)
    service = np.concatenate([r.pop("service_minutes") for r in routes])
    driver, ours = (sum(r[k] for r in routes) for k in ("driver_minutes", "our_minutes"))
    report = {
        "seconds_per_instance": SECONDS,
        "solomon": solved,
        "amazon": {
            "routes": len(routes), "stops": sum(r["stops"] for r in routes),
            "driver_minutes": round(driver, 1), "our_minutes": round(ours, 1),
            "driving_time_saved": round(1 - ours / driver, 4),
            "windows": sum(r["windows"] for r in routes),
            "windows_met": sum(r["windows_met"] for r in routes),
            "service_minutes_quantiles": {
                q: round(float(np.quantile(service, q / 100)), 2) for q in (5, 25, 50, 75, 95)
            },
            "service_between_1_and_5_minutes": round(float(((service >= 1) & (service <= 5)).mean()), 4),
        },
    }
    out = ROOT / "results" / "routing_validation.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
