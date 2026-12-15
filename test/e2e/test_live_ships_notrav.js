const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const http = require('http'); const { spawn } = require('child_process');
// A save whose traveller has no part groups still hands its starships and multi-tools to Blender (a player 2026-12-15:
// DryDock open with 11 ships, the add-on said "No starships (open a save in DryDock)": travellerShare stopped before
// sending anything when the traveller's DescriptorGroups were empty). The synthetic save has no customisation data.
// Usage: node test/e2e/test_live_ships_notrav.js <fixture dir from test/make_fixture.py> <scratch dir>
const [FX, SP] = process.argv.slice(2); const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
(async () => {
  const cfg = path.join(SP, 'ntcfg'), root = path.join(SP, 'ntroot'), home = path.join(SP, 'nthome');
  for (const d of [cfg, root, home]) fs.rmSync(d, { recursive: true, force: true });
  fs.mkdirSync(path.join(root, 'st_76561198000000000'), { recursive: true }); fs.mkdirSync(path.join(home, 'Documents'), { recursive: true });
  for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync(path.join(FX, f), path.join(root, 'st_76561198000000000', f));
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', root, '-port', '48073'], { env: { ...process.env, HOME: home, XDG_CONFIG_HOME: cfg, HSE_BLENDER: '/nonexistent' } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1400, height: 950 } });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  try {
    await p.goto(url); await p.evaluate(() => localStorage.setItem('hse-find-asked', '1'));
    await p.waitForSelector('.slot-row'); await p.click('.slot-row'); await p.waitForSelector('#app:not(.hidden)');
    const want = await p.evaluate(() => ({ groups: travellerGroups().length, ships: coverItems().filter((x) => x.kind === 'ship' && x.scene).length }));
    console.log('     save', JSON.stringify(want));
    ok('the test save has starships and no traveller part groups', want.ships > 0 && want.groups === 0);
    const lj = JSON.parse(fs.readFileSync(path.join(cfg, 'HarmoniousSaveEditor', 'live.json'), 'utf8'));
    const get = () => new Promise((res) => http.get({ host: '127.0.0.1', port: lj.port, path: '/api/live/build?addon=1.43.0', headers: { 'X-Live-Token': lj.token } }, (r) => { let s = ''; r.on('data', (c) => { s += c; }); r.on('end', () => res(JSON.parse(s))); }));
    let info = {}; for (let t = 0; t < 20; t++) { await p.waitForTimeout(500); info = await get(); if ((info.ships || []).length) break; }
    ok('Blender\'s check-in lists the save\'s starships', (info.ships || []).length === want.ships);
    ok('no traveller is offered when the save has none to build', !info.traveller);
    ok('no page errors', !errs.length); if (errs.length) console.log(errs);
  } finally { await b.close(); proc.kill(); }
  console.log(fails.length ? `\n${fails.length} FAILED` : '\nALL PASS'); process.exit(fails.length ? 1 : 0);
})();
