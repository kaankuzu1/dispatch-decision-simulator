import { createDemo } from "./demo";

export type Option = {
  wait: number;
  pursue: string[];
  expected_completed: number;
  completed_quantiles: [number, number];
  risk: number;
  risk_low: number;
  risk_high: number;
  expected_newly_late: number;
  expected_extra_delay: number;
  p95_extra_delay: number;
  failed_waiting: number;
  expected_hold: number;
};

export type Product = {
  id: string;
  name: string;
  order: string;
  low: number;
  mode: number;
  high: number;
  on_board: [number, number, number];
};

export type Decision = {
  id: number;
  created: string;
  truck: string;
  wait: number;
  recommended_wait: number;
  max_risk: number;
  risk: number;
  expected_completed: number;
};

export type Truck = {
  id: string;
  hub: string;
  departure: number;
  orders: number;
  missing: number;
  vans: number;
  hub_slack: number;
  options: Option[];
  recommendation: { wait: number; action: string; reason: string; stopped_by: string };
  products: Product[];
  simulations: number;
  milliseconds: number;
};

export type Operation = { now: number; max_wait: number; trucks: (Truck & { decision: Decision | null })[] };

export type ProductChange = { id: string; low: number; mode: number; high: number };

export type Ask = {
  max_risk: number;
  max_extra_delay: number;
  scenarios: number;
  seed: number;
  products: ProductChange[];
};

export type Point = [number, number];

export type Network = {
  centre: { name: string; lon: number; lat: number };
  hub: { name: string; lon: number; lat: number };
  trip: { minutes: number; km: number; line: Point[] };
  vans: {
    id: string;
    stops: {
      id: string;
      order: string;
      street: string;
      lon: number;
      lat: number;
      window: [number, number];
      line: Point[];
    }[];
  }[];
};

export type Side = {
  departure: number;
  hub_arrival: number;
  unloaded: number;
  completed_orders: string[];
  vans: {
    id: string;
    departure: number;
    stops: { id: string; arrived: number; delivered: number; late: boolean }[];
  }[];
};

export type Replay = {
  truck: string;
  wait: number;
  recommended_wait: number;
  index: number;
  scenarios: number;
  clock_start: number;
  missing_orders: string[];
  missing_products: { name: string; order: string }[];
  newly_late: number;
  extra_delay: number;
  conditions: { trip: number; traffic: number; unload: number };
  now: Side;
  wait_side: Side;
};

export type Strategy = { id: string; name: string; rule: string };

export type StrategyScore = {
  strategy: string;
  name: string;
  operations: number;
  missing_completed: number;
  order_completion: number;
  completed_per_truck: number;
  newly_late_per_truck: number;
  risk: number;
  over_limit: number;
  extra_delay: number;
  p95_extra_delay: number;
  failed_waiting: number;
  mean_hold: number;
  decision_ms: number;
};

export type ExperimentConfig = {
  strategies: string[];
  operations: number;
  futures: number;
  scenarios: number;
  max_risk: number;
  fixed_minutes: number;
  seed: number;
  prep_error: number;
  traffic_error: number;
  prep_noise: number;
};

export type Experiment = {
  id: number;
  created: string;
  status: "running" | "done" | "failed";
  source: "generated" | "uploaded";
  config: ExperimentConfig;
  summary: StrategyScore[] | null;
  segments: { label: string; summary: StrategyScore[] }[] | null;
  seconds: number | null;
  progress: number;
};

async function call<T>(path: string, body?: unknown, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    ...(body === undefined
      ? {}
      : { method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } }),
  });
  if (!response.ok) {
    const detail = await response.json().then(
      (b) => b.detail,
      () => null,
    );
    if (typeof detail === "string") throw new Error(detail);
    if (Array.isArray(detail)) throw new Error(detail.map((d) => `${d.loc?.at(-1)}: ${d.msg}`).join(". "));
    throw new Error(`The server answered with an error (${response.status}).`);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export type Api = {
  /** Shown when the first request gets no answer. */
  unavailable: string;
  operation(maxRisk: number, maxExtraDelay: number): Promise<Operation>;
  simulate(truck: string, ask: Ask, signal?: AbortSignal): Promise<Truck>;
  network(truck: string): Promise<Network>;
  replay(
    truck: string, ask: Ask & { wait: number | null; future: string; index: number }, signal?: AbortSignal,
  ): Promise<Replay>;
  decide(ask: Ask & { truck: string; wait: number }): Promise<Decision>;
  clearDecisions(): Promise<void>;
  strategies(): Promise<Strategy[]>;
  experiments(): Promise<Experiment[]>;
  startExperiment(ask: ExperimentConfig & { operations_csv?: string }): Promise<Experiment>;
  /** Link to a file: "template", "3-results" or "3-operations". */
  csv(name: string): string;
};

const server: Api = {
  unavailable: "The simulation server is not answering. Start it with: uv run python -m dispatchsim",
  operation: (maxRisk, maxExtraDelay) => call(`/operation?max_risk=${maxRisk}&max_extra_delay=${maxExtraDelay}`),
  simulate: (truck, ask, signal) => call(`/trucks/${truck}/simulate`, ask, { signal }),
  network: (truck) => call(`/trucks/${truck}/network`),
  replay: (truck, ask, signal) => call(`/trucks/${truck}/replay`, ask, { signal }),
  decide: (ask) => call("/decisions", ask),
  clearDecisions: () => call("/decisions", undefined, { method: "DELETE" }),
  strategies: () => call("/strategies"),
  experiments: () => call("/experiments"),
  startExperiment: (ask) => call("/experiments", ask),
  csv: (name) => `/api/experiments/${name.replace("-", "/")}.csv`,
};

export const demo = import.meta.env.MODE === "demo" ? createDemo() : null;
export const api: Api = demo ?? server;
