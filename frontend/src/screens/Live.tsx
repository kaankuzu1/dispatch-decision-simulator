import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type Ask, type Network, type ProductChange, type Replay, type Side } from "../api";
import { clock, minutes, number, plural, waitLabel } from "../format";
import { linkedCamera, type MapHandle, RouteMap } from "../parts/RouteMap";
import { type CustomerView, customers, lastMoment, status } from "../replay";
import type { Settings } from "./Decide";

const SPEEDS = [1, 2, 5, 10];
const FUTURES = [
  { id: "typical", name: "Typical day", note: "the future closest to average" },
  { id: "worst", name: "Bad day", note: "the future where waiting hurts most" },
  { id: "random", name: "Random", note: "any of the simulated futures" },
];

export function Live(props: {
  truck: string;
  trucks: { id: string; departure: number; missing: number }[];
  onTruck: (id: string) => void;
  settings: Settings;
  changes: ProductChange[];
  wait: number | null;
  onWait: (w: number) => void;
}) {
  const { truck, settings, changes } = props;
  const [future, setFuture] = useState("typical");
  const [draw, setDraw] = useState(1);
  const [network, setNetwork] = useState<{ truck: string; data: Network } | null>(null);
  const [replay, setReplay] = useState<Replay | null>(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(5);
  const [time, setTime] = useState(0);
  const exact = useRef(0);
  const handles = useRef(new Set<MapHandle>());
  const camera = useMemo(linkedCamera, []);

  useEffect(() => {
    setSelected(null);
    api.network(truck).then((data) => setNetwork({ truck, data }), (e: Error) => setError(e.message));
  }, [truck]);

  const ask: Ask = useMemo(() => ({ ...settings, products: changes }), [settings, changes]);
  useEffect(() => {
    const abort = new AbortController();
    api.replay(truck, { ...ask, wait: props.wait, future, index: draw * 37 }, abort.signal).then(
      (r) => {
        setReplay(r);
        setError("");
      },
      (e: Error) => e.name !== "AbortError" && setError(e.message),
    );
    return () => abort.abort();
  }, [truck, ask, props.wait, future, draw]);

  const paint = useCallback(() => handles.current.forEach((h) => h.draw(exact.current)), []);
  const seek = useCallback(
    (t: number) => {
      exact.current = t;
      setTime(t);
      paint();
    },
    [paint],
  );
  const ready = useCallback((h: MapHandle) => {
    handles.current.add(h);
    h.draw(exact.current);
    return () => {
      handles.current.delete(h);
    };
  }, []);

  const end = replay ? Math.ceil(lastMoment(replay)) + 1 : 0;
  useEffect(() => {
    if (!playing || !end) return;
    let frame = 0;
    let before = performance.now();
    let told = 0;
    const step = (at: number) => {
      // Cap the step so a background tab does not jump ahead.
      exact.current = Math.min(end, exact.current + (Math.min(at - before, 250) / 1000) * speed);
      before = at;
      paint();
      if (at - told > 120 || exact.current >= end) {
        told = at;
        setTime(exact.current);
      }
      if (exact.current >= end) setPlaying(false);
      else frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [playing, speed, end, paint]);

  const fits = replay && network && replay.truck === network.truck && replay.truck === truck;
  const sides = useMemo(
    () => (fits ? [customers(network.data, replay.now), customers(network.data, replay.wait_side)] : null),
    [fits, network, replay],
  );
  useEffect(paint, [paint, sides, selected]);

  const advised = replay?.recommended_wait ?? 0;
  const wait = props.wait ?? advised;
  const chosen = props.trucks.find((t) => t.id === truck);
  const person = sides && selected ? sides.map((s) => s.find((c) => c.id === selected)!) : null;

  return (
    <main className="live">
      <div className="live-bar">
        <label>
          Truck
          <select value={truck} onChange={(e) => { setPlaying(false); seek(0); props.onTruck(e.target.value); }}>
            {props.trucks.map((t) => (
              <option key={t.id} value={t.id}>{t.id}, {clock(t.departure)}, {t.missing} incomplete</option>
            ))}
          </select>
        </label>
        <label>
          Compare with
          <select value={wait} onChange={(e) => props.onWait(Number(e.target.value))}>
            {Array.from({ length: 16 }, (_, w) => (
              <option key={w} value={w}>
                {waitLabel(w)}{w === advised ? " (recommended)" : ""}
              </option>
            ))}
          </select>
        </label>
        <fieldset className="segmented">
          <legend>Future</legend>
          {FUTURES.map((f) => (
            <button key={f.id} type="button" aria-pressed={future === f.id} title={f.note}
              onClick={() => { setFuture(f.id); if (f.id === "random") setDraw((d) => d + 1); }}>
              {f.name}
            </button>
          ))}
        </fieldset>
        {replay && (
          <p className="live-verdict">
            {verdict(replay, chosen?.missing ?? 0)}{" "}
            <small>
              Both maps have the same {minutes(replay.conditions.trip + replay.conditions.traffic)} trip to the hub
              and the same traffic.
            </small>
          </p>
        )}
      </div>
      {error && <p className="error" role="alert">{error}</p>}

      <div className="maps">
        {fits && sides
          ? ([replay.now, replay.wait_side] as Side[]).map((side, i) => (
              <section key={i} className="map-side">
                <Tally
                  title={i ? waitLabel(replay.wait) : "Dispatch now"} side={side} people={sides[i]} before={sides[0]}
                  time={time} missing={replay.missing_orders} start={replay.clock_start} second={i === 1}
                />
                <RouteMap
                  key={truck} network={network.data} side={side} people={sides[i]}
                  missing={replay.missing_orders} selected={selected} onSelect={setSelected} onReady={ready}
                  camera={camera} label={i ? `Map if the truck waits up to ${wait} minutes` : "Map if the truck leaves now"}
                />
              </section>
            ))
          : <p className="lead loading">Loading the route network…</p>}
      </div>

      <div className="transport">
        <button className="primary play" disabled={!fits}
          onClick={() => { if (time >= end) seek(0); setPlaying((p) => !p); }}>
          {playing ? "Pause" : time >= end && end ? "Replay" : "Play"}
        </button>
        <output className="transport-clock">{replay ? clock(replay.clock_start + time) : "--:--"}</output>
        <input
          type="range" min={0} max={end || 1} step={0.1} value={time} aria-label="Time of day"
          aria-valuetext={replay ? clock(replay.clock_start + time) : ""}
          onChange={(e) => seek(Number(e.target.value))}
        />
        <fieldset className="segmented">
          <legend>Speed</legend>
          {SPEEDS.map((s) => (
            <button key={s} type="button" aria-pressed={speed === s} title={`${plural(s, "minute")} per second`}
              onClick={() => setSpeed(s)}>
              {s} min/s
            </button>
          ))}
        </fieldset>
      </div>

      <div className="live-foot">
        <p className="key">
          <span className="dot waiting" /> not delivered yet <span className="dot ontime" /> on time{" "}
          <span className="dot late" /> late <span className="dot missing" /> order incomplete
        </p>
        {person && replay ? (
          <Person people={person as [CustomerView, CustomerView]} replay={replay} wait={wait} onClose={() => setSelected(null)} />
        ) : (
          <label className="pick">
            Click a customer on the map, or
            <select value="" onChange={(e) => setSelected(e.target.value)} disabled={!sides}>
              <option value="">choose one</option>
              {sides && people(sides).map((c) => (
                <option key={c.id} value={c.id}>{c.street} ({c.van}){c.note}</option>
              ))}
            </select>
          </label>
        )}
      </div>
    </main>
  );
}

/** Customers the wait affects first, then the rest. */
function people([now, wait]: CustomerView[][]) {
  return now
    .map((c, i) => ({ ...c, newly: wait[i].late && !c.late, note: wait[i].late ? (c.late ? ", late either way" : ", late only if waiting") : "" }))
    .sort((a, b) => Number(b.newly) - Number(a.newly) || Number(b.late) - Number(a.late) || a.street.localeCompare(b.street));
}

function verdict(r: Replay, missing: number) {
  if (r.wait === 0) return "Pick a wait to compare with leaving now.";
  const done = r.wait_side.completed_orders.length - r.now.completed_orders.length;
  const held = r.wait_side.departure - r.now.departure;
  if (held < 0.05) return "Nothing could be on board in time, so the truck leaves at once in both.";
  const late = r.newly_late ? `makes ${plural(r.newly_late, "more customer")} late` : "makes nobody else late";
  return `In this future the truck waits ${minutes(held)}. That completes ${number(done, 0)} of ${plural(missing, "order")} and ${late}.`;
}

function Tally(props: {
  title: string; side: Side; people: CustomerView[]; before: CustomerView[]; time: number; missing: string[];
  start: number; second: boolean;
}) {
  const { side, people, time } = props;
  const states = people.map((c) => status(c, time));
  const late = states.filter((s) => s === "late").length;
  const newly = people.filter((_, i) => states[i] === "late" && !props.before[i].late).length;
  const delivered = people.filter((c) => c.delivered <= time).length;
  const incomplete = props.missing.length - (time >= side.departure ? side.completed_orders.length : 0);
  const stage =
    time < side.departure ? "Loading at the depot"
    : time < side.hub_arrival ? "Truck on its way to the hub"
    : time < side.unloaded ? "Unloading at the hub"
    : delivered === people.length ? "All delivered" : "Vans delivering";
  return (
    <header className="tally">
      <div>
        <h2 className={props.second ? "plate" : "plate plain"}>{props.title}</h2>
        <small>{stage}. Truck {time < side.departure ? "leaves" : "left"} at {clock(props.start + side.departure)}</small>
      </div>
      <dl>
        <div className={late ? "bad" : ""}>
          <dt>Late</dt><dd>{late}{newly > 0 && <small> {newly} new</small>}</dd>
        </div>
        <div><dt>Incomplete</dt><dd>{incomplete}</dd></div>
        <div><dt>Delivered</dt><dd>{delivered}<small> of {people.length}</small></dd></div>
      </dl>
    </header>
  );
}

function Person(props: { people: [CustomerView, CustomerView]; replay: Replay; wait: number; onClose: () => void }) {
  const [now, wait] = props.people;
  const at = (t: number) => clock(props.replay.clock_start + t);
  const later = wait.delivered - now.delivered;
  const past = (c: CustomerView) => c.delivered - c.window[1];
  const product = props.replay.missing_products.filter((p) => p.order === now.order).map((p) => p.name.toLowerCase());
  const tell = (c: CustomerView) => (c.late ? `${at(c.delivered)}, ${minutes(past(c))} late` : `${at(c.delivered)}, on time`);
  return (
    <section className="person" aria-live="polite">
      <div>
        <h2>{now.street}</h2>
        <small>{now.van}, window {at(now.window[0])} to {at(now.window[1])}{product.length > 0 && `, waiting for ${product.join(" and ")}`}</small>
      </div>
      <dl>
        <div className={now.late ? "bad" : ""}><dt>Dispatch now</dt><dd>{tell(now)}</dd></div>
        <div className={wait.late ? "bad" : ""}><dt>{waitLabel(props.wait)}</dt><dd>{tell(wait)}</dd></div>
        <div><dt>Difference</dt><dd>{later < 0.05 ? "none" : `${minutes(later)} later`}</dd></div>
      </dl>
      <button className="quiet" onClick={props.onClose}>Close</button>
    </section>
  );
}
