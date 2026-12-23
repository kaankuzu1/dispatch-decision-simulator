"""Builds operations: real Eindhoven routes plus synthetic depot data."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, replace
from functools import cache
from importlib.resources import files

import numpy as np

from .model import Customer, Hub, Operation, Product, Traffic, Tri, Van, Warehouse

WINDOW_MINUTES = 20.0
VAN_STAGGER = 0.75  # vans leave the hub this many minutes apart
CATALOGUE = [
    "Milk", "Chicken", "Baby formula", "Bread", "Eggs", "Yoghurt", "Bananas", "Salad", "Butter",
    "Ground coffee", "Oat drink", "Salmon", "Frozen peas", "Nappies", "Apples", "Cheese",
]


@cache
def network_data() -> dict:
    return json.loads((files("dispatchsim") / "data" / "eindhoven.json").read_text())


@cache
def networks() -> dict[str, dict]:
    return {n["id"]: n for n in network_data()["networks"]}


@dataclass(frozen=True)
class Spec:
    """Everything synthetic about one operation. Serialises to CSV."""

    id: str
    network: str
    departure: float  # minutes after midnight
    hub_buffer: float  # expected idle minutes between unloading and the first van
    window_slack: float  # average minutes between planned delivery and end of window
    products: tuple[Product, ...]
    window_seed: int = 0


def build(spec: Spec) -> Operation:
    net = networks()[spec.network]
    minutes = net["trip"]["minutes"]
    trip = Tri(minutes * 0.92, minutes * 1.02, minutes * 1.35)
    traffic, hub, service = Traffic(), Hub(net["hub"]["name"]), Tri(1, 2, 5)
    rng = np.random.default_rng([spec.window_seed, 7])

    first_van = trip.mean + traffic.truck_delay.mean + hub.unload.mean + spec.hub_buffer
    slowdown = 1 + traffic.van_slowdown_per_minute * traffic.truck_delay.mean
    vans, number = [], 0
    for v, van in enumerate(net["vans"]):
        planned = first_van + v * VAN_STAGGER
        clock, stops = planned, []
        for stop in van["stops"]:
            number += 1
            travel = stop["leg"]["minutes"]
            clock += travel * traffic.leg_noise.mean * slowdown * traffic.rush(spec.departure + clock)
            clock += service.mean
            end = clock + spec.window_slack * rng.uniform(0.6, 1.4)
            stops.append(Customer(
                id=f"C{number:03d}", order_id=f"O{number:03d}", travel=travel,
                window_start=float(end - WINDOW_MINUTES), window_end=float(end),
                label=stop["street"], lon=stop["lon"], lat=stop["lat"],
            ))
        vans.append(Van(f"Van {v + 1}", float(planned), tuple(stops)))

    # Spread the incomplete orders over the customers, the same way every time.
    orders = [c.order_id for van in vans for c in van.stops]
    given = {p.order_id for p in spec.products if p.order_id in orders}
    spare = iter([o for o in rng.permutation(orders).tolist() if o not in given])
    placed: dict[str, str] = {}
    products = []
    for p in spec.products:
        if p.order_id not in orders:
            placed.setdefault(p.order_id, next(spare))
        products.append(replace(p, order_id=placed.get(p.order_id, p.order_id)))

    return Operation(
        id=spec.id, truck=spec.id, clock_start=spec.departure, total_orders=len(orders),
        products=tuple(products), vans=tuple(vans), hub=hub, trip=trip, service=service,
        warehouse=Warehouse(), traffic=traffic, network=spec.network,
    )


def _products(*items: tuple[str, float, float, float]) -> tuple[Product, ...]:
    return tuple(
        Product(f"P{i + 1}", name, f"#{i + 1}", Tri(low, mode, high))
        for i, (name, low, mode, high) in enumerate(items)
    )


def todays_specs() -> list[Spec]:
    """The fixed synthetic afternoon shown on the dashboard."""
    five = 17 * 60
    return [
        Spec("T1", "T1", five, 7.5, 13, _products(
            ("Milk", 1, 2, 4), ("Chicken", 2.5, 4, 6.5), ("Baby formula", 5, 8, 13)), 11),
        Spec("T2", "T2", five + 5, 5, 12, (), 12),
        Spec("T3", "T3", five + 10, 3, 11, _products(
            ("Bread", 0.5, 1, 2.5), ("Eggs", 1, 3, 6), ("Salmon", 3, 5, 9), ("Bananas", 2, 6, 10),
            ("Ground coffee", 6, 9, 14)), 13),
        Spec("T4", "T4", five + 15, 6, 12, _products(("Nappies", 14, 18, 26)), 14),
        Spec("T5", "T5", five + 20, 12, 14, _products(
            ("Yoghurt", 1, 3, 5), ("Salad", 3, 5, 8), ("Cheese", 4, 7, 10), ("Oat drink", 5, 8, 12)), 15),
        Spec("T6", "T6", five + 25, -1, 9, _products(
            ("Butter", 2, 4, 7), ("Frozen peas", 3, 6, 9)), 16),
    ]


def random_specs(count: int, seed: int) -> list[Spec]:
    specs = []
    for i in range(count):
        rng = np.random.default_rng([seed, i, 1])
        products = []
        names = rng.permutation(CATALOGUE)
        for k in range(int(rng.integers(1, 7))):
            mode = rng.uniform(1.5, 10)
            low, high = mode * rng.uniform(0.5, 0.85), mode * rng.uniform(1.2, 2.0)
            products.append(Product(
                f"P{k + 1}", str(names[k]), f"#{k + 1}",
                Tri(round(low, 2), round(mode, 2), round(high, 2)),
            ))
        specs.append(Spec(
            id=f"R{i + 1:04d}", network=str(rng.choice(sorted(networks()))),
            departure=float(rng.integers(16 * 60 + 30, 18 * 60 + 31)),
            hub_buffer=round(float(rng.uniform(-2, 14)), 2),
            window_slack=round(float(rng.uniform(6, 18)), 2),
            products=tuple(products), window_seed=int(rng.integers(0, 2**31)),
        ))
    return specs


CSV_COLUMNS = [
    "operation_id", "network", "departure", "hub_buffer", "window_slack", "window_seed",
    "product", "order", "prep_low", "prep_mode", "prep_high",
]


def specs_to_csv(specs: list[Spec]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for s in specs:
        clock = f"{int(s.departure) // 60:02d}:{int(s.departure) % 60:02d}"
        head = [s.id, s.network, clock, s.hub_buffer, s.window_slack, s.window_seed]
        for p in s.products or (None,):
            tail = [p.name, p.order_id, p.prep.low, p.prep.mode, p.prep.high] if p else [""] * 5
            writer.writerow(head + tail)
    return out.getvalue()


class CsvError(ValueError):
    pass


def _number(row: dict, column: str, line: int, low: float, high: float) -> float:
    try:
        value = float(row[column])
    except ValueError:
        raise CsvError(f"Line {line}: {column} must be a number, got '{row[column]}'.") from None
    if not low <= value <= high:
        raise CsvError(f"Line {line}: {column} must be between {low:g} and {high:g}, got {value:g}.")
    return value


def specs_from_csv(text: str, limit: int = 2000) -> list[Spec]:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    absent = [c for c in CSV_COLUMNS if c not in (reader.fieldnames or [])]
    if absent:
        raise CsvError(f"Missing column{'s' if len(absent) > 1 else ''}: {', '.join(absent)}.")
    specs: dict[str, Spec] = {}
    for line, raw in enumerate(reader, start=2):
        row = {k: (v or "").strip() for k, v in raw.items() if k}
        key = row["operation_id"]
        if not key:
            raise CsvError(f"Line {line}: operation_id is empty.")
        if row["network"] not in networks():
            raise CsvError(f"Line {line}: network must be one of {', '.join(sorted(networks()))}.")
        try:
            hours, minutes = (int(x) for x in row["departure"].split(":"))
        except ValueError:
            raise CsvError(f"Line {line}: departure must look like 17:00.") from None
        if not (0 <= hours < 24 and 0 <= minutes < 60):
            raise CsvError(f"Line {line}: departure must look like 17:00.")
        spec = specs.get(key) or Spec(
            key, row["network"], hours * 60.0 + minutes,
            _number(row, "hub_buffer", line, -60, 120), _number(row, "window_slack", line, 0, 240),
            (), int(_number(row, "window_seed", line, 0, 2**31)),
        )
        if row["product"]:
            low, mode, high = (_number(row, c, line, 0, 240) for c in ("prep_low", "prep_mode", "prep_high"))
            if not low <= mode <= high:
                raise CsvError(f"Line {line}: expected prep_low <= prep_mode <= prep_high.")
            i = len(spec.products) + 1
            if i > 20:
                raise CsvError(f"Line {line}: at most 20 missing products per operation.")
            spec = replace(spec, products=(*spec.products, Product(
                f"P{i}", row["product"], row["order"] or f"#{i}", Tri(low, mode, high))))
        specs[key] = spec
        if len(specs) > limit:
            raise CsvError(f"At most {limit} operations per file.")
    if not specs:
        raise CsvError("The file has no operations.")
    return list(specs.values())
