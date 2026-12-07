// The traveller builder in the browser (a test, owner 2026-12-06): DryDock's own Go model builder, compiled to
// WebAssembly, reading the game's archives the person picked. Nothing leaves the computer.
importScripts('wasm_exec.js');
let ready;
const start = () => ready || (ready = (async () => {
  const go = new Go();
  const r = await WebAssembly.instantiateStreaming(fetch('hse.wasm'), go.importObject);
  go.run(r.instance);
  for (let i = 0; i < 50 && typeof hseOpenPaks !== 'function'; i++) await new Promise((ok) => setTimeout(ok, 20));
})());
onmessage = async (e) => {
  const { files, groups, name, look } = e.data, say = (m) => postMessage({ say: m }), t = {};
  try {
    let s = performance.now(); await start(); t.load = performance.now() - s;
    say('Reading the archives…');
    s = performance.now(); const o = await hseOpenPaks(files); t.open = performance.now() - s; t.paks = o.paks; t.files = o.files;
    say(`Read ${o.paks} archives (${o.files.toLocaleString()} files). Building the body…`);
    s = performance.now(); const plain = await hseTraveller(groups.join(','), name, look ? JSON.stringify(look) : '', false); t.body = performance.now() - s; t.plainBytes = plain.length;
    say('Painting the textures in your colours…');
    s = performance.now(); const glb = await hseTraveller(groups.join(','), name, look ? JSON.stringify(look) : '', true); t.textures = performance.now() - s; t.bytes = glb.length;
    postMessage({ done: true, glb, t }, [glb.buffer]);
  } catch (err) { postMessage({ error: err.message || String(err), t }); }
};
