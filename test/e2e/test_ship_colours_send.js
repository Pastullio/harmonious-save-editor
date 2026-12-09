const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const http = require('http'); const { spawn } = require('child_process');
// Colours picked in Blender go into the ship in the save (owner 2026-12-08: "if I added this to DryDock, would it show
// in game?"): the add-on POSTs them to /api/live/starship/colours with the live token, the open page picks them up,
// asks which ship of that model gets them, writes the slot's colour list and switches "use old colours" off.
// Usage: node test/e2e/test_ship_colours_send.js <fixture dir from test/make_fixture.py> <scratch dir>
const [FX, SP] = process.argv.slice(2); const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
(async () => {
  const cfg = path.join(SP, 'sccfg'), root = path.join(SP, 'scroot'), home = path.join(SP, 'schome');
  for (const d of [cfg, root, home]) fs.rmSync(d, { recursive: true, force: true });
  fs.mkdirSync(path.join(root, 'st_76561198000000000'), { recursive: true }); fs.mkdirSync(path.join(home, 'Documents'), { recursive: true });
  for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync(path.join(FX, f), path.join(root, 'st_76561198000000000', f));
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', root, '-port', '48071'], { env: { ...process.env, HOME: home, XDG_CONFIG_HOME: cfg, HSE_BLENDER: '/nonexistent' } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1400, height: 950 } });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  try {
    await p.goto(url); await p.evaluate(() => localStorage.setItem('hse-find-asked', '1'));
    await p.waitForSelector('.slot-row'); await p.click('.slot-row'); await p.waitForSelector('#app:not(.hidden)');
    const lj = JSON.parse(fs.readFileSync(path.join(cfg, 'HarmoniousSaveEditor', 'live.json'), 'utf8'));
    const post = (body, token = lj.token) => new Promise((res) => {
      const data = JSON.stringify(body);
      const rq = http.request({ host: '127.0.0.1', port: lj.port, path: '/api/live/starship/colours', method: 'POST', headers: { 'X-Live-Token': token, 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(data) } }, (r) => { let s = ''; r.on('data', (c) => { s += c; }); r.on('end', () => res({ status: r.statusCode, body: s })); });
      rq.end(data);
    });
    // a ship in the save to send colours for, with its slot set to use old colours
    const ship = await p.evaluate(() => {
      const list = g(ps(), 'ShipOwnership'), i = list.findIndex((s) => s instanceof Map && str(g(s, 'Resource', 'Filename')) && !isCorvetteEntry(s));
      // the synthetic save has no customisation list: give it the game's shape (23 entries, ships at 3-8 and 17-22)
      if (!Array.isArray(g(ps(), 'CharacterCustomisationData'))) {
        const M = (o) => new Map(Object.entries(o).map(([k, v]) => [k, v && typeof v === 'object' && !Array.isArray(v) ? M(v) : v]));
        set(ps(), 'CharacterCustomisationData', Array.from({ length: 23 }, () => fromPlain(M({ SelectedPreset: '^', CustomData: { DescriptorGroups: [], PaletteID: '^', Colours: [], TextureOptions: [], BoneScales: [], Scale: 1 } }))));
      }
      if (!Array.isArray(g(ps(), 'ShipUsesLegacyColours'))) set(ps(), 'ShipUsesLegacyColours', list.map(() => true));
      const legacy = g(ps(), 'ShipUsesLegacyColours'); if (Array.isArray(legacy)) legacy[i] = true;
      const s = list[i]; return { i, scene: str(g(s, 'Resource', 'Filename')), seed: str((seedOf(s) || [])[1]), name: str(g(s, 'Name')), hasLegacy: Array.isArray(legacy) };
    });
    console.log('     ship', JSON.stringify(ship));
    // the game's ship colours (the app reads them from customisationcolourpalettes.mbin; this save has no game files)
    await p.evaluate(() => { PALS.p = { SHIP: [{ name: 'Red', rgb: [0.87, 0.404, 0.404] }, { name: 'Green', rgb: [0.439216, 0.666667, 0.454902] }, { name: 'Dark red', rgb: [0.503, 0.225, 0.225] }, { name: 'White', rgb: [1, 1, 1] }],
      SHIP_METALLIC: [{ name: 'Red', rgb: [0.717, 0.539, 0.539] }, { name: 'Green', rgb: [0.482, 0.645, 0.493] }] }; });
    ok('without the live token the colours are refused', (await post({ ref: { scene: ship.scene }, colours: [{ p: 'Paint', a: 'Primary', rgb: [0, 1, 0] }] }, 'wrong')).status !== 200);
    const r = await post({ ref: { name: ship.name, scene: ship.scene, seed: ship.seed }, colours: [{ p: 'Paint', a: 'Primary', rgb: [0.1, 0.8, 0.2] }, { p: 'Undercoat', a: 'Alternative4', rgb: [0.9, 0.1, 0.1] }] });
    ok('Blender can send colours', r.status === 200 && JSON.parse(r.body).ok);
    await p.waitForFunction(() => document.querySelector('#dlg').open && /Colours from Blender/.test(document.querySelector('#dlgTitle').textContent), null, { timeout: 10000 });
    ok('the dialog says they are the game\'s own colours', /game's own ship swatches/.test(await p.textContent('#dlgBody')));
    ok('DryDock asks which ship gets them, offering the same ship', await p.$eval('#scSlot', (s, i) => s.value === String(i), ship.i) && (await p.$$('.sc-sw')).length === 2);
    await p.click('#dlgActs button:has-text("Use these colours")');
    await p.waitForFunction(() => !document.querySelector('#dlg').open);
    const after = await p.evaluate((i) => {
      const cc = g(ps(), 'CharacterCustomisationData'), cd = g(cc[shipCcdIndex(i)], 'CustomData'), cols = g(cd, 'Colours') || [];
      const find = (p, a) => { const x = cols.find((c) => str(g(c, 'Palette', 'Palette')).replace(/^\^/, '') === p && str(g(c, 'Palette', 'ColourAlt')) === a); return x ? (g(x, 'Colour') || []).map(num) : null; };
      const legacy = g(ps(), 'ShipUsesLegacyColours');
      return { n: cols.length, paint: find('Paint', 'Primary'), under: find('Undercoat', 'Alternative4'), legacy: Array.isArray(legacy) ? legacy[i] : null, dirty: S.dirty };
    }, ship.i);
    console.log('     after', JSON.stringify(after));
    ok('the slot gets the full colour list with the new colours, as the game\'s own swatches (green and red)', after.n >= 300 && after.paint && Math.abs(after.paint[1] - 0.666667) < 1e-4 && after.under && Math.abs(after.under[0] - 0.87) < 1e-4);
    ok('"use old colours" is off for that ship', !ship.hasLegacy || after.legacy === false);
    ok('nothing is written until Save to game', !!after.dirty);
    // handed over once only
    await p.waitForTimeout(4000);
    ok('the colours are offered once', !(await p.evaluate(() => document.querySelector('#dlg').open)));
    // a ship that isn't in the save
    await post({ ref: { name: 'Iron Vulture', scene: 'MODELS/COMMON/SPACECRAFT/DROPSHIPS/DROPSHIP_PROC.SCENE.MBIN', seed: '0x1' }, colours: [{ p: 'Paint', a: 'Primary', rgb: [0, 0, 1] }] });
    await p.waitForFunction(() => document.querySelector('#dlg').open, null, { timeout: 10000 });
    ok('a ship not in the save says to load it in first', /isn't in this save/.test(await p.textContent('#dlgBody')));
    // a ship on the metallic set takes its swatches
    const metal = await p.evaluate((i) => { const cc = g(ps(), 'CharacterCustomisationData'), cd = g(cc[shipCcdIndex(i)], 'CustomData'); set(cd, 'PaletteID', '^SHIP_METALLIC');
      applyShipColours(i, [['Paint', 'Primary', [0.1, 0.8, 0.2]]], swatchesFor(PALS.p, slotPaletteID(i)));
      const x = g(cd, 'Colours').find((c) => str(g(c, 'Palette', 'Palette')).replace(/^\^/, '') === 'Paint' && str(g(c, 'Palette', 'ColourAlt')) === 'Primary'); return g(x, 'Colour').map(num); }, ship.i);
    ok('a ship on the metallic colour set gets its metallic swatch', Math.abs(metal[0] - 0.482) < 1e-6);
    ok('the ship\'s look says which colour set it uses', await p.evaluate((i) => shipLook(i).pal === 'SHIP_METALLIC', ship.i));
    ok('no page errors', !errs.length); if (errs.length) console.log(errs);
  } catch (e) { console.log(e); fails.push('crashed'); }
  await b.close(); proc.kill();
  console.log(fails.length ? `${fails.length} FAILED` : 'ALL PASS'); process.exit(fails.length ? 1 : 0);
})();
