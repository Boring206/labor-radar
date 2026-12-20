// Static build only: loads Pyodide and the rule engine off the page's main thread, then answers checks.
import { loadPyodide } from "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs";

const ready = (async () => {
  const py = await loadPyodide();
  await py.loadPackage("pydantic");
  py.unpackArchive(await (await fetch("/engine.zip")).arrayBuffer(), "zip");
  py.runPython(await (await fetch("/static/engine_entry.py")).text());
  return py.globals.get("check");
})();
ready.then(() => postMessage({ ready: true }), () => {});

onmessage = async ({ data: { id, record, lang, markdown } }) => {
  try {
    postMessage({ id, out: (await ready)(record, lang, markdown) });
  } catch (error) {
    postMessage({ id, error: String(error?.message ?? error) });
  }
};
