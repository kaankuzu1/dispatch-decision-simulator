import { Map as MapLibre, Marker, NavigationControl, setWorkerUrl, type GeoJSONSource, type StyleSpecification } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { useEffect, useRef } from "react";
import type { Network, Side } from "../api";
import { type CustomerView, position, type Status, status, vehicles } from "../replay";

setWorkerUrl(workerUrl);

const STYLE_URL = "https://tiles.openfreemap.org/styles/positron";
const EMPTY: StyleSpecification = {
  version: 8,
  sources: {},
  layers: [{ id: "background", type: "background", paint: { "background-color": "#eef1f3" } }],
};

let style: Promise<StyleSpecification> | null = null;
/** The base map is decoration: without a connection the routes still show. */
function baseStyle() {
  style ??= fetch(STYLE_URL, { signal: AbortSignal.timeout(6000) })
    .then((r) => (r.ok ? r.json() : Promise.reject(new Error("no base map"))))
    .catch(() => {
      style = null;
      return EMPTY;
    });
  return style;
}

export type MapHandle = { draw: (time: number) => void };

function icon(kind: "truck" | "van" | "hub" | "centre", text: string) {
  const el = document.createElement("div");
  el.className = `mark mark-${kind}`;
  el.textContent = text;
  return el;
}

export function RouteMap(props: {
  network: Network;
  side: Side;
  people: CustomerView[];
  missing: string[];
  selected: string | null;
  onSelect: (id: string | null) => void;
  onReady: (handle: MapHandle) => () => void;
  camera: { share: (map: MapLibre) => () => void };
  label: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<MapLibre | null>(null);
  const latest = useRef(props);
  latest.current = props;

  useEffect(() => {
    let gone = false;
    let cleanup = () => {};
    const { network, camera, onReady } = latest.current;
    baseStyle().then((base) => {
      if (gone || !box.current) return;
      const points = [
        [network.centre.lon, network.centre.lat],
        ...network.vans.flatMap((v) => v.stops.map((s) => [s.lon, s.lat])),
      ];
      const lons = points.map((p) => p[0]);
      const lats = points.map((p) => p[1]);
      const made = new MapLibre({
        container: box.current,
        style: base,
        bounds: [[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]],
        fitBoundsOptions: { padding: 36 },
        attributionControl: { compact: true, customAttribution: "Routes: OSRM" },
        dragRotate: false,
        pitchWithRotate: false,
      });
      made.touchZoomRotate.disableRotation();
      made.addControl(new NavigationControl({ showCompass: false }), "top-right");
      map.current = made;
      const leave = camera.share(made);
      let stop = () => {};

      made.on("load", () => {
        const line = (coordinates: number[][], kind: string) => ({
          type: "Feature" as const, properties: { kind }, geometry: { type: "LineString" as const, coordinates },
        });
        made.addSource("roads", {
          type: "geojson",
          data: {
            type: "FeatureCollection",
            features: [
              line(network.trip.line, "trip"),
              ...network.vans.map((v) => line(v.stops.flatMap((s) => s.line), "van")),
            ],
          },
        });
        made.addLayer({
          id: "roads", type: "line", source: "roads",
          layout: { "line-join": "round", "line-cap": "round" },
          paint: {
            "line-color": ["match", ["get", "kind"], "trip", "#14212b", "#6f8fb5"],
            "line-width": ["match", ["get", "kind"], "trip", 3, 1.6],
            "line-opacity": ["match", ["get", "kind"], "trip", 0.55, 0.6],
          },
        });
        made.addSource("people", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
        made.addLayer({
          id: "people", type: "circle", source: "people",
          layout: {
            "circle-sort-key": ["case", ["get", "selected"], 3, ["get", "missing"], 2,
              ["==", ["get", "status"], "late"], 1, 0],
          },
          paint: {
            "circle-radius": ["case", ["get", "selected"], 10, ["==", ["get", "status"], "late"], 7, 5.5],
            "circle-color": ["match", ["get", "status"], "on-time", "#0b6bcb", "late", "#d23f12", "#ffffff"],
            "circle-stroke-color": ["case", ["get", "selected"], "#14212b", ["get", "missing"], "#14212b",
              ["match", ["get", "status"], "waiting", "#8796a3", "#ffffff"]],
            "circle-stroke-width": ["case", ["get", "selected"], 3, ["get", "missing"], 3, 1.5],
          },
        });
        made.on("click", (e) => {
          const r = 6;
          const hit = made.queryRenderedFeatures(
            [[e.point.x - r, e.point.y - r], [e.point.x + r, e.point.y + r]], { layers: ["people"] },
          )[0];
          latest.current.onSelect(hit ? String(hit.properties.id) : null);
        });
        made.on("mouseenter", "people", () => (made.getCanvas().style.cursor = "pointer"));
        made.on("mouseleave", "people", () => (made.getCanvas().style.cursor = ""));

        new Marker({ element: icon("centre", "Depot") }).setLngLat([network.centre.lon, network.centre.lat]).addTo(made);
        new Marker({ element: icon("hub", "Hub") }).setLngLat([network.hub.lon, network.hub.lat]).addTo(made);
        const truckMark = new Marker({ element: icon("truck", "Truck") })
          .setLngLat([network.centre.lon, network.centre.lat]).addTo(made);
        const vanMarks = network.vans.map((_, i) =>
          new Marker({ element: icon("van", String(i + 1)) }).setLngLat([network.hub.lon, network.hub.lat]).addTo(made),
        );

        let shown = "";
        let fleetOf: Side | null = null;
        let fleet = vehicles(network, latest.current.side);
        const draw = (time: number) => {
          const { people, side, missing, selected } = latest.current;
          if (fleetOf !== side) {
            fleet = vehicles(network, side);
            fleetOf = side;
          }
          truckMark.getElement().hidden = time >= side.unloaded;
          truckMark.setLngLat(position(fleet.truck, time));
          fleet.vans.forEach((van, i) => {
            vanMarks[i].getElement().hidden = time < van.legs[0].from;
            vanMarks[i].setLngLat(position(van, time));
          });
          const states: Status[] = people.map((c) => status(c, time));
          const key = `${states.join()}|${selected}|${missing.join()}`;
          if (key === shown) return;
          shown = key;
          const completed = time >= side.departure ? new Set(side.completed_orders) : new Set<string>();
          made.getSource<GeoJSONSource>("people")?.setData({
            type: "FeatureCollection",
            features: people.map((c, i) => ({
              type: "Feature",
              properties: {
                id: c.id, status: states[i], selected: c.id === selected,
                missing: missing.includes(c.order) && !completed.has(c.order),
              },
              geometry: { type: "Point", coordinates: [c.lon, c.lat] },
            })),
          });
        };
        stop = onReady({ draw });
      });
      cleanup = () => {
        stop();
        leave();
        map.current = null;
        made.remove();
      };
    });
    return () => {
      gone = true;
      cleanup();
    };
  }, [props.network]);

  return <div ref={box} className="map" role="region" aria-label={props.label} />;
}

/** Moving one map moves the other. */
export function linkedCamera() {
  const maps = new Set<MapLibre>();
  let busy = false;
  return {
    share(map: MapLibre) {
      maps.add(map);
      const follow = () => {
        if (busy) return;
        busy = true;
        for (const other of maps) {
          if (other !== map) other.jumpTo({ center: map.getCenter(), zoom: map.getZoom() });
        }
        busy = false;
      };
      map.on("move", follow);
      return () => {
        maps.delete(map);
      };
    },
  };
}
