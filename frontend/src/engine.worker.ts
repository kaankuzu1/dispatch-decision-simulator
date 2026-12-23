/** Runs the Python engine inside the page: Pyodide, NumPy and this project's own package. */
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";

type Answer = (request: string, progress?: (done: number, total: number) => void) => string;

async function load(engine: string): Promise<Answer> {
  const [{ loadPyodide }, archive] = await Promise.all([
    import(/* @vite-ignore */ `${PYODIDE}pyodide.mjs`),
    fetch(engine).then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error("engine not found")))),
  ]);
  const python = await loadPyodide({ indexURL: PYODIDE });
  await python.loadPackage("numpy");
  python.unpackArchive(archive, "zip");
  return python.pyimport("dispatchsim.demo").answer;
}

let ready: Promise<Answer> | null = null;

/** Python errors arrive as a traceback; the last line holds the message meant for people. */
function message(error: unknown) {
  const last = String((error as Error)?.message ?? error).trim().split("\n").at(-1)!;
  const problem = last.match(/^dispatchsim\.service\.Problem: (.*)$/);
  return problem ? problem[1] : `The simulation stopped: ${last}`;
}

self.onmessage = async ({ data }: MessageEvent<{ engine: string } | { id: number; request: string }>) => {
  if ("engine" in data) {
    ready = load(data.engine);
    ready.then(() => self.postMessage({ ready: true }), () => self.postMessage({ ready: false }));
    return;
  }
  const { id, request } = data;
  try {
    const answer = await ready!;
    const result = answer(request, (done, total) => self.postMessage({ id, progress: [done, total] }));
    self.postMessage({ id, result });
  } catch (error) {
    self.postMessage({ id, error: message(error) });
  }
};
