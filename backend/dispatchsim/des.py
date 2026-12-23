"""Event-by-event reference model in SimPy.

Runs one future under one plan and returns the event log that drives the live
route screen.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import simpy

from .model import Operation, Plan
from .sampling import Futures


@dataclass
class Event:
    time: float
    kind: str
    subject: str
    detail: dict = field(default_factory=dict)


@dataclass
class Trace:
    events: list[Event]
    departure: float
    hub_arrival: float
    unloaded: float
    loaded: dict[str, float]
    van_departure: dict[str, float]
    arrived: dict[str, float]
    delivered: dict[str, float]
    completed_orders: list[str]


def run(op: Operation, future: Futures, plan: Plan) -> Trace:
    if future.count != 1:
        raise ValueError("the event model replays exactly one future")
    env = simpy.Environment()
    events: list[Event] = []
    loaded: dict[str, float] = {}
    van_departure: dict[str, float] = {}
    arrived: dict[str, float] = {}
    delivered: dict[str, float] = {}
    marks: dict[str, float] = {}

    def log(kind: str, subject: str, **detail) -> None:
        events.append(Event(env.now, kind, subject, detail))

    pickers = simpy.Resource(env, capacity=max(1, op.warehouse.pickers))
    on_board = {p.id: env.event() for p in op.products}
    unloaded = env.event()

    def prepare(i: int):
        product = op.products[i]
        with pickers.request() as turn:
            yield turn
            yield env.timeout(float(future.prep[0, i]))
        log("product_available", product.id, order=product.order_id)
        yield env.timeout(op.warehouse.load_minutes)
        loaded[product.id] = env.now
        # The truck may already be gone; the log still shows when it would have been ready.
        on_board[product.id].succeed()

    def truck():
        yield env.timeout(max(0.0, float(future.truck_ready[0])))
        log("truck_ready", op.truck)
        wanted = [on_board[i] for i in on_board if i in plan.pursue]
        if wanted and plan.cap > env.now:
            yield env.all_of(wanted) | env.timeout(plan.cap - env.now)
        # Let products that finish loading at this exact minute get on.
        yield env.timeout(0)
        marks["departure"] = env.now
        marks["aboard"] = {p for p, t in loaded.items() if t <= env.now}
        log("truck_dispatched", op.truck)
        yield env.timeout(float(future.trip[0]) + float(future.traffic[0]))
        marks["hub"] = env.now
        log("arrived_at_hub", op.hub.name)
        yield env.timeout(float(future.unload[0]))
        marks["unloaded"] = env.now
        log("unloading_completed", op.hub.name)
        unloaded.succeed()

    slowdown = 1 + op.traffic.van_slowdown_per_minute * float(future.traffic[0])

    def van(v: int):
        yield unloaded
        yield env.timeout(op.hub.van_load_minutes)
        me = op.vans[v]
        if me.planned_departure > env.now:
            yield env.timeout(me.planned_departure - env.now)
        van_departure[me.id] = env.now
        log("van_dispatched", me.id)
        for k, customer in enumerate(me.stops):
            rush = float(op.traffic.rush(op.clock_start + env.now))
            yield env.timeout(customer.travel * float(future.leg[0, v, k]) * slowdown * rush)
            arrived[customer.id] = env.now
            if customer.window_start > env.now:
                yield env.timeout(customer.window_start - env.now)
            yield env.timeout(float(future.service[0, v, k]))
            delivered[customer.id] = env.now
            log("delivery_completed", customer.id, van=me.id, late=env.now > customer.window_end + 1e-9)

    for i in range(len(op.products)):
        env.process(prepare(i))
    env.process(truck())
    for v in range(len(op.vans)):
        env.process(van(v))
    env.run()

    aboard = marks["aboard"]
    completed = [
        o for o in op.missing_orders if all(p.id in aboard for p in op.products if p.order_id == o)
    ]
    return Trace(
        events, marks["departure"], marks["hub"], marks["unloaded"], loaded,
        van_departure, arrived, delivered, completed,
    )
