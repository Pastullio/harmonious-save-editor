const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const { spawn } = require('child_process');
// Build check's Speed modules and flight test (owner 2026-12-20) on a save with corvettes that carry speed modules.
// Usage: node test/e2e/test_flight.js <folder with a save pair> <scratch>
const [FX, SP] = process.argv.slice(2); const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
(async () => {
  const S2 = path.resolve(SP), cfg = path.join(S2, 'flcfg'), root = path.join(S2, 'flroot'), home = path.join(S2, 'flhome');
  for (const d of [cfg, root, home]) fs.rmSync(d, { recursive: true, force: true });
  fs.mkdirSync(path.join(root, 'st_1'), { recursive: true }); fs.mkdirSync(path.join(home, 'Documents'), { recursive: true });
  for (const f of fs.readdirSync(FX).filter((x) => x.endsWith('.hg'))) fs.copyFileSync(path.join(FX, f), path.join(root, 'st_1', f));
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', root, '-port', '48081'], { env: { ...process.env, HOME: home, XDG_CONFIG_HOME: cfg, HSE_BLENDER: '/nonexistent', HSE_GAME: '/nonexistent' } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1400, height: 1000 } });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  const open = async () => { await p.waitForSelector('.slot-row'); await p.click('.slot-row'); await p.waitForSelector('#app:not(.hidden)'); await p.evaluate(() => go('shipwright')); };
  try {
    await p.addInitScript(() => { localStorage.setItem('hse-find-asked', '1'); localStorage.setItem('hse-folds', JSON.stringify({ 'bc-flight': true })); });
    await p.goto(url); await open();
    // the corvette with the most speed modules
    const pick = await p.evaluate(() => { let best = null; for (const { s, i } of ships()) { if (!isCorvetteEntry(s)) continue; const n = speedSlots(g(s, 'Inventory_TechOnly')).length; if (!best || n > best.n) best = { i, n, name: str(g(s, 'Name')) }; } S.wright.slot = best.i; render(); return best; });
    console.log('     ' + JSON.stringify(pick));
    await p.waitForSelector('.sw-flight .bc-list li');
    const t = await p.evaluate(() => ({ sum: document.querySelector('.sw-flight .bc-sum').textContent, rows: document.querySelectorAll('.sw-flight .bc-list li').length, body: document.querySelector('.sw-flight .bc-body').innerText }));
    console.log('     ' + t.sum); console.log('     ' + t.body.split('\n').slice(0, 14).join(' / '));
    ok('lists the speed modules', t.rows === pick.n && /speed module/.test(t.sum));
    await p.locator('.sw-health').screenshot({ path: path.join(SP, 'flight-1.png') });
    const ids0 = await p.evaluate(() => slotsOf(g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly')).map((s) => str(idOf(s))));
    await p.click('[data-fl="best"]');
    const after = await p.evaluate(() => speedSlots(g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly')).map((x) => x.base + ':' + x.n + '/' + x.L.best));
    ok('every speed module is now the best class', after.every((x) => { const [, a] = x.split(':'); const [n, m] = a.split('/'); return n === m; }));
    ok('others untouched', await p.evaluate((ids0) => { const ids = slotsOf(g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly')).map((s) => str(idOf(s))); return ids.length === ids0.length && ids.every((x, k) => x === ids0[k] || /CV_FIT|CV_LAUN|CV_PULSE|UP_PULSE|UP_LAUN/.test(x)); }, ids0));
    for (const [lv, want] of [['none', 0], ['four', 4], ['half', Math.ceil(pick.n / 2)], ['all', pick.n]]) {
      await p.click(`[data-lv="${lv}"]`);
      const c = await p.evaluate(() => speedSlots(g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly')).filter((x) => x.charged).length);
      const pressed = await p.evaluate((lv) => document.querySelector(`[data-lv="${lv}"]`).getAttribute('aria-pressed'), lv);
      ok(`level ${lv}: ${want} supercharged`, c === Math.min(want, pick.n) && pressed === 'true');
    }
    await p.click('[data-lv="four"]');
    await p.click('[data-fv="haywire"]'); await p.click('[data-lv="none"]'); await p.click('[data-fv="fine"]');
    ok('flight log kept', await p.evaluate(() => document.querySelectorAll('.fl-log li').length === 2));
    await p.locator('.sw-health').screenshot({ path: path.join(SP, 'flight-2.png') });
    // Put it back
    await p.click('[data-fl="back"]'); await p.click('#dlgActs .btn.primary');
    ok('put back restores the grid', await p.evaluate((ids0) => { const inv = g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly'); return slotsOf(inv).map((s) => str(idOf(s))).join() === ids0.join() && chargedSet(inv).size === 60; }, ids0));
    // Optimise: best class, boost within the limit found in flight tests
    // the button sits on the folded bar: fold it shut first, Optimise must work without opening it
    await p.evaluate(() => { document.querySelector('.sw-flight').open = false; });
    await p.click('[data-fl="opt"]');
    ok('Optimise on the bar leaves the fold shut', await p.evaluate(() => !document.querySelector('.sw-flight').open));
    await p.locator('.sw-flight > summary').screenshot({ path: require('path').join(process.argv[3], 'flight-bar.png') });
    await p.evaluate(() => { document.querySelector('.sw-flight').open = true; });
    const o = await p.evaluate(() => { const sp = speedSlots(g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly')); return { b: chargedBoost(sp), c: sp.filter((x) => x.charged).length, best: sp.every((x) => x.n === x.L.best), first: sp.filter((x) => x.L.kind === 'Flight control').every((x) => x.charged), sum: document.querySelector('.sw-flight .bc-sum').textContent }; });
    console.log('     ' + JSON.stringify(o));
    const lim = await p.evaluate(() => ({ l: boostLimit(S.wright.slot), w: wingParts(corvetteHealth(S.wright.slot).objs) }));
    console.log('     wings ' + lim.w + ', limit ' + lim.l);
    ok('Optimise keeps boost within the limit, flight control supercharged', o.best && o.first && o.b <= lim.l + 1e-4 && o.b > 1.5 && /% of the safe limit/.test(o.sum));
    ok('limit follows the wings', lim.l === (lim.w ? 1.73 : 1.84));
    // a build without wing modules: every speed module goes on
    const nw = await p.evaluate(() => { const objs = corvetteHealth(S.wright.slot).objs; const keep = objs.filter((o) => !/B_WNG_/.test(str(g(o, 'ObjectID')))); objs.length = 0; keep.forEach((o) => objs.push(o)); render(); return boostLimit(S.wright.slot); });
    await p.click('[data-fl="opt"]');
    const nwc = await p.evaluate(() => { const sp = speedSlots(g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly')); return { c: sp.filter((x) => x.charged).length, n: sp.length, b: chargedBoost(sp), note: document.querySelector('.fl-opt').innerText }; });
    console.log('     no wings: ' + JSON.stringify(nwc));
    ok('without wings Optimise uses the higher limit', nw === 1.84 && nwc.b <= 1.8401 && /no wing modules/.test(nwc.note) && nwc.c < nwc.n);
    // the owner's tested ships: test 8 within, test 9 over
    ok('limit matches the flight tests', await p.evaluate(() => { const SAFE_BOOST = 1.73; const L = (id, n) => SPEED_LINES.find((x) => x.re.test(id)).boost[n]; const f8 = 3 * L('CV_FIT4', 4) + 2 * L('UP_PULSE4', 4) + 2 * L('CV_PULSE3', 3) + L('CV_LAUN3', 3), s8 = 3 * L('CV_FIT4', 4) + L('UP_PULSE4', 4) + 3 * L('CV_PULSE3', 3) + L('CV_LAUN3', 3); return f8 <= SAFE_BOOST + 1e-6 && s8 <= SAFE_BOOST && f8 + L('CV_LAUN3', 3) > SAFE_BOOST && s8 + L('CV_LAUN3', 3) > SAFE_BOOST; }));
    await p.click('[data-fl="back"]'); await p.click('#dlgActs .btn.primary');
    // test copies of the smallest corvette
    const small = await p.evaluate(() => { let best = null; for (const { s, i } of ships()) { if (!isCorvetteEntry(s)) continue; const n = corvetteHealth(i).objs.length; if (!best || n < best.n) best = { i, n }; } S.wright.slot = best.i; render(); return best; });
    await p.click('[data-fl="copies"]'); await p.waitForSelector('.fl-pick');
    console.log('     ' + await p.evaluate(() => document.querySelector('.fl-parts').textContent));
    await p.click('#dlgActs .btn.primary');
    const copies = await p.evaluate(() => ships().filter(({ s }) => / test /.test(str(g(s, 'Name')))).map(({ s, i }) => ({ i, name: str(g(s, 'Name')), c: speedSlots(g(s, 'Inventory_TechOnly')).filter((x) => x.charged).length, parts: (shipBuild(i) ? g(shipBuild(i), 'Objects').length : 0) })));
    console.log('     ' + JSON.stringify(copies));
    ok('four test copies with their own levels and builds', copies.length === 4 && copies.every((x) => x.parts === small.n) && copies[0].c === 0);
    // write, then read back
    await p.click('#saveBtn');
    for (let k = 0; k < 20 && await p.evaluate(() => S.dirty); k++) { if (await p.evaluate(() => $('#dlg').open)) await p.click('#dlgActs .btn.primary').catch(() => {}); await p.waitForTimeout(500); }
    ok('saved', !(await p.evaluate(() => S.dirty)));
    await p.goto(url); await open();
    const back = await p.evaluate(() => ships().filter(({ s }) => / test /.test(str(g(s, 'Name')))).map(({ s, i }) => str(g(s, 'Name')) + ':' + speedSlots(g(s, 'Inventory_TechOnly')).filter((x) => x.charged).length));
    console.log('     read back: ' + back.join(', '));
    ok('copies read back from the written save', back.length === 4);
    ok('no page errors', !errs.length); if (errs.length) console.log(errs);
  } catch (e) { console.log(e); fails.push('crash'); }
  await b.close(); proc.kill(); console.log(fails.length ? 'FAILED: ' + fails.join(', ') : 'ALL PASS'); process.exit(fails.length ? 1 : 0);
})();
