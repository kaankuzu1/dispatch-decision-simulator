"""Vehicle routing with capacities and time windows.

Ruin and recreate: remove a string of neighbouring customers from a few routes,
put them back greedily, keep the result by simulated annealing. Used to plan the
Eindhoven van routes and checked against the Solomon benchmark.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class RoutingProblem:
    """Node 0 is the depot."""

    cost: np.ndarray  # what is minimised
    travel: np.ndarray  # used for time windows
    demand: np.ndarray
    capacity: float
    ready: np.ndarray
    due: np.ndarray
    service: np.ndarray


@dataclass(frozen=True)
class RoutingResult:
    routes: list[list[int]]
    cost: float
    iterations: int
    seconds: float


def plain_problem(matrix: np.ndarray, capacity: int) -> RoutingProblem:
    """Capacity only, no time windows."""
    n = len(matrix)
    zeros = np.zeros(n)
    demand = np.ones(n)
    demand[0] = 0
    return RoutingProblem(matrix, matrix, demand, capacity, zeros, np.full(n, 1e9), zeros)


def route_cost(cost, route: list[int]) -> float:
    path = [0, *route, 0]
    return float(sum(cost[a][b] for a, b in zip(path, path[1:])))


def is_feasible(p: RoutingProblem, route: list[int]) -> bool:
    if sum(p.demand[c] for c in route) > p.capacity:
        return False
    leave, at = float(p.ready[0]), 0
    for c in route:
        begin = max(leave + p.travel[at][c], p.ready[c])
        if begin > p.due[c] + 1e-7:
            return False
        leave, at = begin + p.service[c], c
    return leave + p.travel[at][0] <= p.due[0] + 1e-7


class _Route:
    __slots__ = ("nodes", "load", "start", "latest")

    def __init__(self, s: _Solver, nodes: list[int]):
        self.nodes = nodes
        self.load = sum(s.demand[c] for c in nodes)
        # Earliest service start going forward, latest feasible start going back.
        start, leave, at = [], s.ready[0], 0
        for c in nodes:
            begin = max(leave + s.travel[at][c], s.ready[c])
            start.append(begin)
            leave, at = begin + s.service[c], c
        latest, bound, nxt = [0.0] * len(nodes), s.due[0], 0
        for i in range(len(nodes) - 1, -1, -1):
            c = nodes[i]
            bound = min(s.due[c], bound - s.travel[c][nxt] - s.service[c])
            latest[i] = bound
            nxt = c
        self.start, self.latest = start, latest


class _Solver:
    def __init__(self, p: RoutingProblem, rng: random.Random, vehicle_cost: float):
        # Plain lists: much faster than numpy for one-at-a-time lookups.
        self.cost, self.travel = p.cost.tolist(), p.travel.tolist()
        self.demand, self.capacity = p.demand.tolist(), p.capacity
        self.ready, self.due = p.ready.tolist(), p.due.tolist()
        self.service = [0.0, *p.service.tolist()[1:]]
        self.rng, self.vehicle_cost = rng, vehicle_cost
        self.near = np.argsort(p.cost, axis=1).tolist()
        self.n = len(self.cost)

    def total(self, routes: list[_Route]) -> float:
        return sum(route_cost(self.cost, r.nodes) for r in routes) + self.vehicle_cost * len(routes)

    def best_position(self, r: _Route, c: int, blink: float) -> tuple[float, int]:
        if r.load + self.demand[c] > self.capacity:
            return math.inf, -1
        cost, travel, service = self.cost, self.travel, self.service
        ready, due, nodes, rand = self.ready[c], self.due[c], r.nodes, self.rng.random
        best, where, size = math.inf, -1, len(nodes)
        prev, leave = 0, self.ready[0]
        for i in range(size + 1):
            arrive = leave + travel[prev][c]
            if arrive > due:
                break
            nxt = nodes[i] if i < size else 0
            begin = arrive if arrive > ready else ready
            limit = r.latest[i] if i < size else self.due[0]
            if begin + service[c] + travel[c][nxt] <= limit + 1e-9:
                delta = cost[prev][c] + cost[c][nxt] - cost[prev][nxt]
                if delta < best and rand() >= blink:
                    best, where = delta, i
            if i < size:
                prev = nxt
                leave = r.start[i] + service[nxt]
        return best, where

    def recreate(self, routes: list[_Route], absent: list[int], blink: float) -> list[_Route]:
        how = self.rng.random()
        if how < 0.4:
            self.rng.shuffle(absent)
        elif how < 0.6:
            absent.sort(key=lambda c: -self.demand[c])
        elif how < 0.8:
            absent.sort(key=lambda c: self.due[c] - self.ready[c])
        else:
            absent.sort(key=lambda c: -self.cost[0][c])
        for c in absent:
            best, at, target = math.inf, -1, -1
            for j, r in enumerate(routes):
                delta, i = self.best_position(r, c, blink)
                if delta < best:
                    best, at, target = delta, i, j
            if target < 0:
                routes.append(_Route(self, [c]))
            else:
                nodes = routes[target].nodes
                routes[target] = _Route(self, nodes[:at] + [c] + nodes[at:])
        return routes

    def ruin(self, routes: list[_Route]) -> tuple[list[_Route], list[int]]:
        rng = self.rng
        if len(routes) > 1 and rng.random() < 0.08:
            # Empty the smallest route now and then, otherwise the fleet never shrinks.
            victim = min(range(len(routes)), key=lambda j: len(routes[j].nodes) + rng.random())
            return routes[:victim] + routes[victim + 1 :], list(routes[victim].nodes)
        home = {c: j for j, r in enumerate(routes) for c in r.nodes}
        string = min(10.0, sum(len(r.nodes) for r in routes) / len(routes))
        strings = max(1, int(rng.uniform(1, 40 / (1 + string)) + 0.5))
        gone: set[int] = set()
        touched: set[int] = set()
        for c in self.near[rng.randrange(1, self.n)]:
            if len(touched) >= strings:
                break
            if c == 0 or c in gone or home[c] in touched:
                continue
            nodes = routes[home[c]].nodes
            size = int(rng.uniform(1, min(len(nodes), string) + 1))
            size = min(size, len(nodes))
            i = nodes.index(c)
            first = rng.randint(max(0, i - size + 1), min(i, len(nodes) - size))
            gone.update(nodes[first : first + size])
            touched.add(home[c])
        kept = []
        for j, r in enumerate(routes):
            if j not in touched:
                kept.append(r)
            elif rest := [c for c in r.nodes if c not in gone]:
                kept.append(_Route(self, rest))
        return kept, list(gone)


def solve(
    p: RoutingProblem, seconds: float = 5.0, seed: int = 0, vehicle_cost: float = 0.0
) -> RoutingResult:
    rng = random.Random(seed)
    s = _Solver(p, rng, vehicle_cost)
    begun = time.perf_counter()
    current = s.recreate([], list(range(1, s.n)), 0.0)
    cost = s.total(current)
    best, best_cost = current, cost
    hot = 0.01 * sum(route_cost(s.cost, r.nodes) for r in current)
    cold, iterations = hot / 200, 0
    while (spent := time.perf_counter() - begun) < seconds:
        temperature = hot * (cold / hot) ** (spent / seconds)
        candidate = s.recreate(*s.ruin(current), 0.01)
        value = s.total(candidate)
        if value < cost - temperature * math.log(rng.random() or 1e-12):
            current, cost = candidate, value
            if value < best_cost - 1e-9:
                best, best_cost = candidate, value
        iterations += 1
    routes = [r.nodes for r in best]
    return RoutingResult(
        routes, sum(route_cost(s.cost, r) for r in routes), iterations, time.perf_counter() - begun
    )


def parse_solomon(text: str) -> RoutingProblem:
    rows = [line.split() for line in text.splitlines()]
    capacity = next(float(r[1]) for r in rows if len(r) == 2 and r[0].isdigit())
    data = np.array([[float(x) for x in r] for r in rows if len(r) == 7 and r[0].isdigit()])
    xy = data[:, 1:3]
    distance = np.hypot(*(xy[:, None, :] - xy[None, :, :]).transpose(2, 0, 1))
    return RoutingProblem(
        distance, distance, data[:, 3], capacity, data[:, 4], data[:, 5], data[:, 6]
    )
