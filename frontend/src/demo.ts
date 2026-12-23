/** The same calls as the server API, answered inside the page. Used by the public demo. */
import type { Api, Ask, Decision, Experiment, Network, Operation, Replay, Strategy, Truck } from "./api";

declare const __BUILD__: string;
const asset = (name: string) => new URL(`${import.meta.env.BASE_URL}${name}?${__BUILD__}`, location.href).href;
const UNAVAILABLE = "The simulation engine could not be loaded. Check your connection and reload the page.";

type Start = {
  operation: { now: number; max_wait: number; trucks: Truck[] };
  strategies: Strategy[];
  networks: Record<string, Network>;
  replays: Record<string, Replay>;
  template_csv: string;
};

export type EngineState = "loading" | "ready" | "failed";

class Engine {
  state: EngineState = "loading";
  private worker = new Worker(new URL("./engine.worker.ts", import.meta.url), { type: "module" });
  private waiting = new Map<number, { done: (v: never) => void; fail: (e: Error) => void; progress?: (share: number) => void }>();
  private last: Promise<unknown> = Promise.resolve();
  private next = 1;

  constructor(private onState: (state: EngineState) => void = () => {}) {
    this.worker.onmessage = ({ data }) => {
      if ("ready" in data) return this.settle(data.ready ? "ready" : "failed");
      const call = this.waiting.get(data.id);
      if (data.progress) return call?.progress?.(data.progress[0] / data.progress[1]);
      this.waiting.delete(data.id);
      if (data.error) call?.fail(new Error(data.error));
      else call?.done(JSON.parse(data.result) as never);
    };
    this.worker.onerror = () => this.settle("failed");
    this.worker.postMessage({ engine: asset("engine.zip") });
  }

  private settle(state: EngineState) {
    this.state = state;
    if (state === "failed") {
      this.waiting.forEach((call) => call.fail(new Error(UNAVAILABLE)));
      this.waiting.clear();
    }
    this.onState(state);
  }

  /** One request at a time, so a request that was cancelled while queued costs nothing. */
  ask<T>(ask: string, body: object, signal?: AbortSignal, progress?: (share: number) => void): Promise<T> {
    const run = () =>
      new Promise<T>((done, fail) => {
        if (signal?.aborted) return fail(new DOMException("Cancelled", "AbortError"));
        if (this.state === "failed") return fail(new Error(UNAVAILABLE));
        const id = this.next++;
        this.waiting.set(id, { done, fail, progress });
        this.worker.postMessage({ id, request: JSON.stringify({ ...body, ask }) });
      });
    const result = this.last.then(run, run);
    this.last = result.catch(() => {});
    return result;
  }
}

export function createDemo(): Api & { watch: (listener: (state: EngineState) => void) => () => void } {
  const listeners = new Set<(state: EngineState) => void>();
  const engine = new Engine((state) => listeners.forEach((l) => l(state)));
  let labEngine: Engine | null = null; // of its own, so an experiment does not hold up the other screens
  const start: Promise<Start> = fetch(asset("start.json")).then((r) =>
    r.ok ? r.json() : Promise.reject(new Error("The demo data could not be loaded. Reload the page.")));
  start.then((s) => (files.template = s.template_csv), () => {});

  const decisions: Decision[] = [];
  const experiments: Experiment[] = [];
  const files: Record<string, string> = {};
  const links: Record<string, string> = {};

  const standard = (a: { max_risk: number; max_extra_delay: number }) => a.max_risk === 0.05 && a.max_extra_delay === 10;
  const untouched = (a: Ask) => standard(a) && a.scenarios === 1000 && a.seed === 42 && a.products.length === 0;

  return {
    unavailable: UNAVAILABLE,
    watch(listener) {
      listeners.add(listener);
      listener(engine.state);
      return () => listeners.delete(listener);
    },
    async operation(max_risk, max_extra_delay) {
      const body = standard({ max_risk, max_extra_delay })
        ? (await start).operation
        : await engine.ask<Start["operation"]>("dashboard", { max_risk, max_extra_delay });
      return {
        ...body,
        trucks: body.trucks.map((t) => ({ ...t, decision: decisions.findLast((d) => d.truck === t.id) ?? null })),
      } satisfies Operation;
    },
    async simulate(truck, ask, signal) {
      if (engine.state !== "ready" && untouched(ask)) {
        const found = (await start).operation.trucks.find((t) => t.id === truck);
        if (found) return { ...found, milliseconds: 0 }; // worked out in advance, so there is no time to show
      }
      return engine.ask("simulate", { ...ask, truck }, signal);
    },
    network: async (truck) => (await start).networks[truck],
    async replay(truck, ask, signal) {
      if (untouched(ask) && ask.wait === null && ask.future === "typical") return (await start).replays[truck];
      return engine.ask("replay", { ...ask, truck }, signal);
    },
    async decide(ask) {
      const made = await engine.ask<Omit<Decision, "id" | "created">>("decision", ask);
      const decision = { ...made, id: decisions.length + 1, created: new Date().toISOString() };
      decisions.push(decision);
      return decision;
    },
    clearDecisions: async () => void (decisions.length = 0),
    strategies: async () => (await start).strategies,
    experiments: async () => [...experiments].reverse(),
    async startExperiment(ask) {
      const { operations_csv, ...config } = ask;
      const run: Experiment = {
        id: experiments.length + 1, created: new Date().toISOString(), status: "running",
        source: operations_csv === undefined ? "generated" : "uploaded", config, summary: null, segments: null,
        seconds: null, progress: 0,
      };
      if (!labEngine || labEngine.state === "failed") labEngine = new Engine();
      type Finished = Pick<Experiment, "summary" | "segments" | "seconds"> & {
        operations: number; operations_csv: string; results_csv: string;
      };
      let accepted = () => {};
      const checked = new Promise<void>((done) => (accepted = done));
      const finished = labEngine
        .ask<Finished>("experiment", ask, undefined, (share) => {
          run.progress = share;
          accepted();
        })
        .then(({ operations, operations_csv, results_csv, ...result }) => {
          files[`${run.id}-operations`] = operations_csv;
          files[`${run.id}-results`] = results_csv;
          Object.assign(run, result, { status: "done", progress: 1, config: { ...config, operations } });
        });
      if (operations_csv !== undefined) {
        await Promise.race([checked, finished]); // a bad file is refused here, before the run is listed
      }
      finished.catch(() => (run.status = "failed"));
      experiments.push(run);
      return { ...run };
    },
    csv(name) {
      if (!(name in files)) return "#/lab";
      return (links[name] ??= URL.createObjectURL(new Blob([files[name]], { type: "text/csv" })));
    },
  };
}
