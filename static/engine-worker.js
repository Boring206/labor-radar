// Static build only: loads Pyodide and the rule engine off the page's main thread, then answers checks.
import { loadPyodide } from "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs";

// When its largest file is cut off, Pyodide prints this and then waits forever instead of failing.
const warn = console.warn;
console.warn = (...args) => {
  warn(...args);
  if (String(args[0]).startsWith("wasm instantiation failed")) postMessage({ broken: args[0] });
};

async function read(path) {
  const response = await fetch(new URL(path, import.meta.url));
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response;
}

// Everything downloads at once: Python, pydantic, and the engine's own files.
const ready = (async () => {
  const [py, engine, entry] = await Promise.all([
    loadPyodide({ packages: ["pydantic"] }),
    read("../engine.zip").then((r) => r.arrayBuffer()),
    read("engine_entry.py").then((r) => r.text()),
  ]);
  py.unpackArchive(engine, "zip");
  py.runPython(entry);
  return { check: py.globals.get("check"), draft: py.globals.get("draft") };
})();
ready.then(() => postMessage({ ready: true }), (error) => postMessage({ broken: String(error?.message ?? error) }));

onmessage = async ({ data }) => {
  try {
    const api = await ready;
    const out = data.kind === "draft"
      ? api.draft(data.text, data.today)
      : api.check(data.record, data.lang, data.markdown);
    postMessage({ id: data.id, out });
  } catch (error) {
    postMessage({ id: data.id, error: String(error?.message ?? error) });
  }
};
