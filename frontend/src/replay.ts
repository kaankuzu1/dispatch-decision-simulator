import type { Network, Point, Replay, Side } from "./api";

/** A stretch of road driven between two moments. */
type Leg = { from: number; to: number; line: Point[]; along: number[] };

export type Vehicle = { id: string; legs: Leg[]; appears: number };

export type CustomerView = {
  id: string;
  order: string;
  street: string;
  van: string;
  lon: number;
  lat: number;
  window: [number, number];
  delivered: number;
  late: boolean;
};

export type Status = "waiting" | "on-time" | "late";

function measure(line: Point[]): number[] {
  const along = [0];
  for (let i = 1; i < line.length; i++) {
    const dx = (line[i][0] - line[i - 1][0]) * Math.cos((line[i][1] * Math.PI) / 180);
    const dy = line[i][1] - line[i - 1][1];
    along.push(along[i - 1] + Math.hypot(dx, dy));
  }
  return along;
}

const leg = (from: number, to: number, line: Point[]): Leg => ({ from, to, line, along: measure(line) });

export function vehicles(network: Network, side: Side): { truck: Vehicle; vans: Vehicle[] } {
  return {
    truck: {
      id: "Truck",
      appears: -Infinity,
      legs: [leg(side.departure, side.hub_arrival, network.trip.line)],
    },
    vans: side.vans.map((van, v) => {
      let free = van.departure;
      const legs = van.stops.map((stop, k) => {
        const drive = leg(free, stop.arrived, network.vans[v].stops[k].line);
        free = stop.delivered;
        return drive;
      });
      return { id: van.id, appears: side.unloaded, legs };
    }),
  };
}

export function position(vehicle: Vehicle, time: number): Point {
  const { legs } = vehicle;
  const current = legs.findLast((l) => l.from <= time) ?? legs[0];
  const share = Math.min(1, Math.max(0, (time - current.from) / Math.max(1e-9, current.to - current.from)));
  const { line, along } = current;
  const goal = share * along[along.length - 1];
  const i = Math.max(1, along.findIndex((d) => d >= goal));
  if (line.length < 2) return line[0];
  const span = along[i] - along[i - 1];
  const t = span > 0 ? (goal - along[i - 1]) / span : 0;
  return [
    line[i - 1][0] + t * (line[i][0] - line[i - 1][0]),
    line[i - 1][1] + t * (line[i][1] - line[i - 1][1]),
  ];
}

export function customers(network: Network, side: Side): CustomerView[] {
  return network.vans.flatMap((van, v) =>
    van.stops.map((stop, k) => ({
      id: stop.id,
      order: stop.order,
      street: stop.street,
      van: van.id,
      lon: stop.lon,
      lat: stop.lat,
      window: stop.window,
      delivered: side.vans[v].stops[k].delivered,
      late: side.vans[v].stops[k].late,
    })),
  );
}

/** A customer turns late the moment their window closes without a delivery. */
export function status(customer: CustomerView, time: number): Status {
  if (customer.late && time > customer.window[1]) return "late";
  return time >= customer.delivered ? "on-time" : "waiting";
}

export function lastMoment(replay: Replay): number {
  return Math.max(
    ...[replay.now, replay.wait_side].flatMap((s) => s.vans.flatMap((v) => v.stops.map((c) => c.delivered))),
  );
}
