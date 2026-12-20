// Static build only: loads Pyodide and the rule engine off the page's main thread, then answers checks.
import { loadPyodide } from "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide.mjs";

const ready = (async () => {
  const py = await loadPyodide();
  await py.loadPackage("pydantic");
  py.unpackArchive(await (await fetch(new URL("../engine.zip", import.meta.url))).arrayBuffer(), "zip");
  py.runPython(await (await fetch(new URL("engine_entry.py", import.meta.url))).text());
  return { check: py.globals.get("check"), draft: py.globals.get("draft") };
})();
ready.then(() => postMessage({ ready: true }), () => {});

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
