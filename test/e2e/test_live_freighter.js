const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const http = require('http'); const { spawn } = require('child_process');
// The freighter's outside and the frigates go to Blender in a list of their own (owner 2026-12-30, a player: "I care about
// the Outside", then "Frigates too?"; owner 2026-12-31: their own button). The synthetic save gets a capital freighter and three frigates here; with a game
// folder holding the freighter models (HSE_GAME or the third argument) the freighter's model is built too.
// Usage: node test/e2e/test_live_freighter.js <fixture dir from test/make_fixture.py> <scratch dir> [PCBANKS with freighter models]
// (HSE_TEST_PYTHON=<python with bpy> also runs the add-on's side, test/e2e/fleet_blender.py)
const [FX, SP, GAME] = process.argv.slice(2); const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
(async () => {
  const cfg = path.join(SP, 'lfcfg'), root = path.join(SP, 'lfroot'), home = path.join(SP, 'lfhome');
  for (const d of [cfg, root, home]) fs.rmSync(d, { recursive: true, force: true });
  fs.mkdirSync(path.join(root, 'st_76561198000000000'), { recursive: true }); fs.mkdirSync(path.join(home, 'Documents'), { recursive: true });
  for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync(path.join(FX, f), path.join(root, 'st_76561198000000000', f));
  const env = { ...process.env, HOME: home, XDG_CONFIG_HOME: cfg, HSE_BLENDER: '/nonexistent' }; if (GAME) env.HSE_GAME = GAME;
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', root, '-port', '48074'], { env });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1400, height: 950 } });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  try {
    await p.goto(url); await p.evaluate(() => localStorage.setItem('hse-find-asked', '1'));
    await p.waitForSelector('.slot-row'); await p.click('.slot-row'); await p.waitForSelector('#app:not(.hidden)');
    const want = await p.evaluate(async () => {
      const pp = ps(), seed = (v) => [true, v];
      set(pp, 'CurrentFreighter', new Map([[keyFor('Filename'), 'MODELS/COMMON/SPACECRAFT/INDUSTRIAL/CAPITALFREIGHTER_PROC.SCENE.MBIN'], [keyFor('Seed'), seed('0x2A3F99')]]));
      set(pp, 'PlayerFreighterName', 'Iron Cathedral');
      const frig = (cls, s, name) => new Map([[keyFor('ResourceSeed'), seed(s)], [keyFor('CustomName'), name], [keyFor('FrigateClass'), new Map([[keyFor('FrigateClass'), cls]])]]);
      set(pp, 'FleetFrigates', [frig('Combat', '0x11', ''), frig('DeepSpace', '0x22', 'Old Whale'), frig('Swarm', '0x33', '')]);
      await travellerShare();
      return { ships: coverItems().filter((x) => x.kind === 'ship' && x.scene).length, fr: freighterRef(), frigs: frigateRefs() };
    });
    ok('the freighter is offered by its name', want.fr && want.fr.name === 'Iron Cathedral (freighter)' && want.fr.seed === '0x2A3F99');
    ok('frigates get the model of their type', want.frigs.length === 3 && /COMBATFRIGATE\.SCENE/.test(want.frigs[0].scene) && /LIVINGFRIGATE_PROC/.test(want.frigs[1].scene) && /SWARMFRIGATE/.test(want.frigs[2].scene));
    ok('frigates are named like the Freighter page names them', want.frigs[0].name === 'Combat frigate 1' && want.frigs[1].name === 'Old Whale (frigate)');
    const lj = JSON.parse(fs.readFileSync(path.join(cfg, 'HarmoniousSaveEditor', 'live.json'), 'utf8'));
    const get = (pth, raw) => new Promise((res) => http.get({ host: '127.0.0.1', port: lj.port, path: pth, headers: { 'X-Live-Token': lj.token } }, (r) => { const c = []; r.on('data', (d) => c.push(d)); r.on('end', () => { const s = Buffer.concat(c); res(raw ? { code: r.statusCode, body: s } : JSON.parse(String(s))); }); }));
    let info = {}; for (let t = 0; t < 20; t++) { await p.waitForTimeout(300); info = await get('/api/live/build?addon=1.45.0'); if ((info.fleet || []).length) break; }
    const names = info.fleet || []; console.log('     Blender lists', JSON.stringify(names));
    ok('Blender lists the freighter, then the frigates, in a list of their own', names.length === 4 && names[0] === 'Iron Cathedral (freighter)' && names[2] === 'Old Whale (frigate)');
    ok('the starship list keeps only starships', (info.ships || []).length === want.ships && !(info.ships || []).some((n) => /freighter|frigate/.test(n)));
    if (GAME || process.env.HSE_GAME) {
      const r = await get('/api/live/starship?i=0&from=fleet', true);
      ok('the freighter\'s model is built (' + r.body.length + ' bytes)', r.code === 200 && r.body.slice(0, 4).toString() === 'glTF' && r.body.length > 1e6);
    }
    // the add-on's own list, in Blender (bpy: HSE_TEST_PYTHON)
    if (process.env.HSE_TEST_PYTHON) {
      const r = require('child_process').spawnSync(process.env.HSE_TEST_PYTHON, ['-u', path.join(__dirname, 'fleet_blender.py'), path.join(__dirname, '../../desktop/addon'), (GAME || process.env.HSE_GAME) ? '1' : '0'], { encoding: 'utf8', timeout: 300000, env: { ...process.env, HSE_LIVE_FILE: path.join(cfg, 'HarmoniousSaveEditor', 'live.json') } });
      const m = /RESULT (.*)/.exec(r.stdout || ''); const b = m ? JSON.parse(m[1]) : {};
      if (!m) console.log((r.stdout || '').slice(-800), (r.stderr || '').slice(-800));
      console.log('     Blender:', JSON.stringify({ ...b, ships: undefined }));
      ok('the add-on lists the freighter and frigates', (b.fleet || []).length === 4 && b.items && b.items[0] === 'Iron Cathedral (freighter)');
      ok('Import draws their own row with its own Add', b.has_row && (b.fleet_ops || []).includes('FLEET') && !b.draw_error);
      if (GAME || process.env.HSE_GAME) {
        ok('Add brings the freighter in as a backdrop', (b.add || [])[0] === 'FINISHED' && (b.backdrops || []).includes('Iron Cathedral (freighter)') && b.objects > 10);
        ok('the camera then draws as far as the freighter reaches', b.clip && b.clip[1] > 3000 && b.clip[1] > b.clip[0]);
      }
    }
    // colours sent back from Blender for the freighter stay in Blender
    await p.evaluate(() => { shipColoursDialog({ ref: { name: 'Iron Cathedral (freighter)', scene: 'MODELS/COMMON/SPACECRAFT/INDUSTRIAL/CAPITALFREIGHTER_PROC.SCENE.MBIN' }, colours: [{ p: 'x', a: 'y', rgb: [1, 0, 0] }] }); }); await p.waitForFunction(() => $('#dlg').open);
    ok('freighter colours are explained, not put on a ship', await p.evaluate(() => /freighter colours/.test($('#dlg').textContent)));
    ok('no page errors', !errs.length); if (errs.length) console.log(errs);
  } finally { await b.close(); proc.kill(); }
  console.log(fails.length ? `\n${fails.length} FAILED` : '\nALL PASS'); process.exit(fails.length ? 1 : 0);
})();
