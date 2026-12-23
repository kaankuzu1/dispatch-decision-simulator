import { useCallback, useEffect, useState } from "react";
import { api, demo, type Operation, type ProductChange } from "./api";
import type { EngineState } from "./demo";
import { clock } from "./format";
import { Decide, type Settings } from "./screens/Decide";
import { Lab } from "./screens/Lab";
import { Live } from "./screens/Live";
import { Operations } from "./screens/Operations";

const TABS = [
  { id: "operations", name: "Operations" },
  { id: "decide", name: "Decision Simulator" },
  { id: "live", name: "Live Routes" },
  { id: "lab", name: "Experiment Lab" },
] as const;
type Tab = (typeof TABS)[number]["id"];

function readHash(): { tab: Tab; truck: string | null } {
  const [tab, truck] = location.hash.replace(/^#\/?/, "").split("/");
  return { tab: TABS.find((t) => t.id === tab)?.id ?? "operations", truck: truck || null };
}

export function App() {
  const [place, setPlace] = useState(readHash);
  const [operation, setOperation] = useState<Operation | null>(null);
  const [error, setError] = useState("");
  const [settings, setSettings] = useState<Settings>({ max_risk: 0.05, max_extra_delay: 10, scenarios: 1000, seed: 42 });
  const [changes, setChanges] = useState<Record<string, ProductChange[]>>({});
  const [waits, setWaits] = useState<Record<string, number | null>>({});

  useEffect(() => {
    const onHash = () => setPlace(readHash());
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);

  const load = useCallback(
    () => api.operation(settings.max_risk, settings.max_extra_delay).then(
      (o) => {
        setOperation(o);
        setError("");
      },
      () => setError(api.unavailable),
    ),
    [settings.max_risk, settings.max_extra_delay],
  );
  useEffect(() => {
    const timer = setTimeout(load, 150);
    return () => clearTimeout(timer);
  }, [load]);

  const go = (tab: Tab, truck?: string) => (location.hash = truck ? `/${tab}/${truck}` : `/${tab}`);
  const known = operation?.trucks.find((t) => t.id === place.truck) ?? operation?.trucks[0];
  const truck = known?.id ?? "";

  return (
    <>
      <header className="top">
        <a className="brand" href="#/operations">Dispatch Decision Simulator</a>
        <nav aria-label="Screens">
          {TABS.map((t) => (
            <a
              key={t.id} aria-current={place.tab === t.id ? "page" : undefined}
              href={`#/${t.id}${t.id === "decide" || t.id === "live" ? `/${truck}` : ""}`}
            >
              {t.name}
            </a>
          ))}
        </nav>
      </header>
      {error && <main className="page"><p className="error" role="alert">{error}</p><button className="quiet" onClick={load}>Try again</button></main>}
      {!operation && !error && <main className="page"><p className="lead">Loading today's trucks…</p></main>}
      {place.tab === "lab" && !error && <Lab />}
      {operation && known && !error && (
        <>
          {place.tab === "operations" && (
            <Operations operation={operation} onOpen={(id) => go("decide", id)} onChanged={load} />
          )}
          {place.tab === "decide" && (
            <>
              <nav className="trucks" aria-label="Trucks">
                {operation.trucks.map((t) => (
                  <a key={t.id} href={`#/decide/${t.id}`} aria-current={t.id === truck ? "page" : undefined}>
                    <b>{clock(t.departure)}</b> {t.id}
                    <small>{t.missing ? `${t.missing} incomplete` : "complete"}</small>
                  </a>
                ))}
              </nav>
              <Decide
                key={truck} truck={truck} settings={settings} onSettings={setSettings}
                changes={changes[truck] ?? NONE} onChanges={(c) => setChanges((all) => ({ ...all, [truck]: c }))}
                wait={waits[truck] ?? null} onWait={(w) => setWaits((all) => ({ ...all, [truck]: w }))}
                onDecided={load} onWatch={() => go("live", truck)}
              />
            </>
          )}
          {place.tab === "live" && (
            <Live
              truck={truck} trucks={operation.trucks} onTruck={(id) => go("live", id)} settings={settings}
              changes={changes[truck] ?? NONE} wait={waits[truck] ?? null}
              onWait={(w) => setWaits((all) => ({ ...all, [truck]: w }))}
            />
          )}
        </>
      )}
      <footer className="foot">
        Streets and driving times around Eindhoven are real (OpenStreetMap, OSRM). Orders, products, depot times and
        delivery windows are synthetic.
        {demo && <DemoNote />}
      </footer>
    </>
  );
}

function DemoNote() {
  const [state, setState] = useState<EngineState>("loading");
  useEffect(() => demo!.watch(setState), []);
  return (
    <p>
      This demo runs the Python engine in your browser. What you do here is not sent to a server and is gone when you
      reload. <a href="https://github.com/kaankuzu1/dispatch-decision-simulator">Source code and results</a>
      <span role="status" className={state}>
        {{ loading: "Starting the simulation engine…", ready: "", failed: api.unavailable }[state]}
      </span>
    </p>
  );
}

const NONE: ProductChange[] = [];
