import { describe, expect, it } from "vitest";
import type { Network, Side } from "./api";
import { clock, percent } from "./format";
import { customers, position, status, vehicles } from "./replay";

const network: Network = {
  centre: { name: "Centre", lon: 0, lat: 0 },
  hub: { name: "Hub", lon: 1, lat: 0 },
  trip: { minutes: 10, km: 1, line: [[0, 0], [0.5, 0], [1, 0]] },
  vans: [
    {
      id: "Van 1",
      stops: [
        { id: "A", order: "O1", street: "First", lon: 2, lat: 0, window: [10, 30], line: [[1, 0], [2, 0]] },
        { id: "B", order: "O2", street: "Second", lon: 3, lat: 0, window: [20, 40], line: [[2, 0], [3, 0]] },
      ],
    },
  ],
};
const side: Side = {
  departure: 2,
  hub_arrival: 12,
  unloaded: 15,
  completed_orders: [],
  vans: [
    {
      id: "Van 1",
      departure: 16,
      stops: [
        { id: "A", arrived: 26, delivered: 28, late: false },
        { id: "B", arrived: 38, delivered: 43, late: true },
      ],
    },
  ],
};

describe("replay", () => {
  const { truck, vans } = vehicles(network, side);

  it("moves the truck along its road", () => {
    expect(position(truck, 0)).toEqual([0, 0]);
    expect(position(truck, 7)[0]).toBeCloseTo(0.5);
    expect(position(truck, 50)).toEqual([1, 0]);
  });

  it("stands still at the door, then drives on", () => {
    expect(position(vans[0], 16)).toEqual([1, 0]);
    expect(position(vans[0], 21)[0]).toBeCloseTo(1.5);
    expect(position(vans[0], 27)[0]).toBeCloseTo(2);
    expect(position(vans[0], 33)[0]).toBeCloseTo(2.5);
  });

  it("marks a customer late when the window closes, not at the door", () => {
    const [a, b] = customers(network, side);
    expect([status(a, 27), status(a, 28), status(a, 99)]).toEqual(["waiting", "on-time", "on-time"]);
    expect([status(b, 40), status(b, 40.1), status(b, 99)]).toEqual(["waiting", "late", "late"]);
  });
});

describe("format", () => {
  it("writes clock times and percentages", () => {
    expect([clock(1020), clock(1079.99), clock(1440)]).toEqual(["17:00", "17:59", "00:00"]);
    expect([percent(0), percent(0.0004), percent(0.041), percent(0.312)]).toEqual(["0%", "<0.1%", "4.1%", "31%"]);
  });
});
