"""Draws of the possible futures.

One `Futures` object holds every random number a simulation needs. Each wait
option is simulated against the *same* object, so a difference between two
options can only come from the decision itself.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .model import Operation


@dataclass(frozen=True)
class Futures:
    prep: np.ndarray  # (scenario, product)
    truck_ready: np.ndarray  # (scenario,)
    trip: np.ndarray  # (scenario,)
    traffic: np.ndarray  # (scenario,)
    unload: np.ndarray  # (scenario,)
    leg: np.ndarray  # (scenario, van, stop), multiplies the travel time
    service: np.ndarray  # (scenario, van, stop)

    @property
    def count(self) -> int:
        return len(self.trip)

    def pick(self, index: int) -> Futures:
        s = slice(index, index + 1)
        return Futures(*(getattr(self, f)[s] for f in self.__dataclass_fields__))


def sample(op: Operation, count: int, seed: int | np.random.SeedSequence) -> Futures:
    root = seed if isinstance(seed, np.random.SeedSequence) else np.random.SeedSequence(seed)
    # One independent stream per quantity: changing the missing products must not
    # reshuffle the traffic.
    streams = [np.random.Generator(np.random.PCG64(s)) for s in root.spawn(7)]
    vans, stops = len(op.vans), max(len(v.stops) for v in op.vans)
    prep = streams[0].random((count, len(op.products)))
    for i, product in enumerate(op.products):
        prep[:, i] = product.prep.quantile(prep[:, i])
    return Futures(
        prep=prep,
        truck_ready=op.truck_ready.quantile(streams[1].random(count)),
        trip=op.trip.quantile(streams[2].random(count)),
        traffic=op.traffic.truck_delay.quantile(streams[3].random(count)),
        unload=op.hub.unload.quantile(streams[4].random(count)),
        leg=op.traffic.leg_noise.quantile(streams[5].random((count, vans, stops))),
        service=op.service.quantile(streams[6].random((count, vans, stops))),
    )
