const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const { spawn } = require('child_process');
// Build check's Speed modules and flight test (owner 2026-12-20) on a save with corvettes that carry speed modules.
// Usage: node test/e2e/test_flight.js <folder with a save pair> <scratch> [a .so whose Flight control modules touch]
const [FX, SP, TOUCH] = process.argv.slice(2); const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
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
    // an installed upgrade one class down, so there is something to raise
    await p.evaluate(() => { const x = speedSlots(g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly')).find((x) => !x.auto); set(x.s, 'Id', '^' + x.L.id(x.L.best - 1) + '#12345'); render(); });
    await p.waitForSelector('[data-fl="best"]');
    const ids1 = await p.evaluate(() => slotsOf(g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly')).map((s) => str(idOf(s))));
    ok('only the installed one could be better', /1 could be a better class/.test(await p.textContent('.sw-flight .bc-sum')));
    await p.click('[data-fl="best"]');
    const after = await p.evaluate(() => speedSlots(g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly')).map((x) => ({ id: str(idOf(x.s)), n: x.n, best: x.L.best, auto: x.auto })));
    ok('installed speed modules are now the best class', after.filter((x) => !x.auto).every((x) => x.n === x.best));
    ok('modules from the build\'s parts keep their class and seed', after.some((x) => x.auto) && after.filter((x) => x.auto).every((x) => ids1.includes(x.id)));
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
    ok('put back restores the grid', await p.evaluate((ids0) => { const inv = g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly'); return slotsOf(inv).map((s) => str(idOf(s))).join() === ids0.join() && chargedSet(inv).size === 60; }, ids1));
    // Optimise with "raises the class too" off: classes and seeds stay, supercharges within the limit
    {
      const cls0 = await p.evaluate(() => speedSlots(g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly')).map((x) => str(idOf(x.s))).join());
      ok('class choice shown, on by default', await p.evaluate(() => document.querySelector('[data-fl="raise"]')?.checked === true));
      await p.uncheck('[data-fl="raise"]');
      ok('choice remembered', await p.evaluate(() => localStorage.getItem('hse-opt-class') === 'keep'));
      await p.click('[data-fl="opt"]');
      const k = await p.evaluate(() => { const sp = speedSlots(g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly')); return { ids: sp.map((x) => str(idOf(x.s))).sort().join(), b: chargedBoost(sp), c: sp.filter((x) => x.charged).length, l: boostLimit(S.wright.slot) }; });
      console.log('     kept classes: ' + JSON.stringify({ b: k.b, c: k.c, l: k.l }));
      ok('Optimise keeps every module and its seed', k.ids === cls0.split(',').sort().join());
      ok('and stays within the limit', k.b <= k.l + 1e-6 && k.c > 0);
      // Revert on the bar, beside Optimise, works with the fold shut
      await p.evaluate(() => { document.querySelector('.sw-flight').open = false; });
      ok('Revert shows on the bar after Optimise', await p.evaluate(() => { const b = document.querySelector('.sw-flight > summary [data-fl="revert"]'); return b && !b.hidden && b.offsetWidth > 0; }));
      await p.click('[data-fl="revert"]'); await p.click('#dlgActs .btn.primary');
      ok('Revert puts the grid back, fold stays shut, button gone', await p.evaluate((ids0) => { const inv = g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly'); const b = document.querySelector('[data-fl="revert"]'); return slotsOf(inv).map((s) => str(idOf(s))).join() === ids0.join() && chargedSet(inv).size === 60 && !document.querySelector('.sw-flight').open && b.hidden; }, ids1));
      await p.evaluate(() => { document.querySelector('.sw-flight').open = true; });
      // the corvette for the developer
      const dev = await p.evaluate(async () => {
        let got = null; const keep = window.downloadBlob; downloadBlob = (n, b) => { got = { n, b }; };
        try { await corvetteDevFile(S.wright.slot); } finally { downloadBlob = keep; }
        const z = await unzip(await got.b.arrayBuffer()); const r = JSON.parse(new TextDecoder().decode(z['flight-check.json']));
        return { name: got.n, files: Object.keys(z).sort().join(), n: r.speedModules.length, lim: r.boostLimit, stats: Object.keys(r.stats).length, parts: r.parts, so: JSON.parse(new TextDecoder().decode(z['so.json'])).Name };
      });
      console.log('     developer file ' + JSON.stringify(dev));
      ok('developer zip has the corvette and the check', /corvette for the developer\.zip$/.test(dev.name) && dev.files === 'about.txt,ccd.json,flight-check.json,objects.json,so.json' && dev.n > 0 && dev.lim === 1.3 && dev.stats === 3 && dev.parts > 0 && typeof dev.so === 'string');
      await p.locator('.sw-livebox').screenshot({ path: path.join(SP, 'livebox.png') });
      ok('the button sits under Get LiveLink', await p.evaluate(() => { const a = document.querySelector('.sw-livebox #liveAddon'), b = document.querySelector('.sw-livebox #liveDevFile'); return !!a && !!b && a.nextElementSibling === b && !document.querySelector('.sw-flight [data-fl="dev"]'); }));
      await p.check('[data-fl="raise"]');
    }
    // Optimise: best class, boost within the limit found in flight tests
    // the button sits on the folded bar: fold it shut first, Optimise must work without opening it
    await p.evaluate(() => { document.querySelector('.sw-flight').open = false; });
    await p.click('[data-fl="opt"]');
    ok('Optimise on the bar leaves the fold shut', await p.evaluate(() => !document.querySelector('.sw-flight').open));
    await p.locator('.sw-flight > summary').screenshot({ path: require('path').join(process.argv[3], 'flight-bar.png') });
    await p.evaluate(() => { document.querySelector('.sw-flight').open = true; });
    const o = await p.evaluate(() => { const sp = speedSlots(g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly')); return { b: chargedBoost(sp), c: sp.filter((x) => x.charged).length, best: sp.every((x) => x.auto || x.n === x.L.best), autoKept: sp.filter((x) => x.auto).every((x) => x.n < 4 || x.L.best === x.n), first: sp.filter((x) => x.L.kind === 'Flight control').every((x) => x.charged), sum: document.querySelector('.sw-flight .bc-sum').textContent }; });
    console.log('     ' + JSON.stringify(o));
    const lim = await p.evaluate(() => ({ l: boostLimit(S.wright.slot) }));
    console.log('     limit ' + lim.l);
    ok('Optimise keeps boost within the limit, flight control supercharged', o.best && o.first && o.b <= lim.l + 1e-4 && o.b > 1.0 && /% of the safe limit/.test(o.sum));
    ok('one limit, 1.30', lim.l === 1.3);
    // which part adds each module (item library stech), shown under Modules from the build's parts
    const pl = await p.evaluate(() => {
      const keep = S.db; const list = [{ id: '^B_COK_D', name: 'Test cockpit', stech: 'CV_FIT1' }, { id: '^B_GEN_1', name: 'Test reactor', stech: 'CV_FIT3' }, { id: '^B_GEN_9', name: 'Fast reactor', stech: 'CV_FIT4' }, { id: '^B_LND_B', name: 'Test gear', stech: 'CV_LAUN2' }, { id: '^B_WNG_A', name: 'Test wing', stech: 'CV_PULSE3' }];
      S.db = { list, byId: new Map(list.map((x) => [x.id, x])) }; render();
      const t = document.querySelector('.sw-flight .fl-parts')?.innerText || ''; S.db = keep; render(); return t;
    });
    console.log('     parts: ' + pl.replace(/\n/g, ' / '));
    ok('lists the modules each part adds, and the part for a better one', /Flight control/.test(pl) && /Test cockpit/.test(pl) && /S class from: Fast reactor/.test(pl) && /Test wing/.test(pl));
    // the owner's tested ships: test 8 within, test 9 over
    ok('limit matches the flight tests', await p.evaluate(() => { const L = (id, n) => SPEED_LINES.find((x) => x.re.test(id)).boost[n]; const fc = L('CV_FIT3', 3) + 2 * L('CV_FIT1', 1); const s8 = fc + L('UP_PULSE4', 4) + 3 * L('CV_PULSE3', 3) + L('CV_LAUN2', 2), s9 = s8 + L('CV_LAUN2', 2), f9 = fc + 2 * L('UP_PULSE4', 4) + 2 * L('CV_PULSE3', 3) + 2 * L('CV_LAUN2', 2); return s8 <= SAFE_BOOST + 1e-6 && s9 > SAFE_BOOST && f9 > SAFE_BOOST; }));
    await p.click('[data-fl="back"]'); await p.click('#dlgActs .btn.primary');
    // Flight control modules side by side (owner 2026-12-22, Pointed Remark): marked in red, Optimise moves them apart
    if (TOUCH) {
      const so = fs.readFileSync(TOUCH, 'utf8').replace(/^\uFEFF/, '');
      const before = await p.evaluate((so) => { const inv = g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly'); const t = fromPlain(C.parseJSON(so)); const ti = g(t, 'Inventory_TechOnly'); set(inv, 'Slots', g(ti, 'Slots')); set(inv, 'SpecialSlots', g(ti, 'SpecialSlots')); render(); return { pairs: touchingFlightCtl(inv), ids: slotsOf(inv).map((s) => str(idOf(s))).sort().join() }; }, so);
      console.log('     pairs ' + JSON.stringify(before.pairs)); ok('finds the Flight control modules that touch each other or a launch thruster', before.pairs.length === 2);
      await p.waitForSelector('.sw-flight .fl-touch');
      ok('Build check says they touch', /Flight control modules need moving apart/.test(await p.textContent('.sw-flight .bc-sum')));
      await p.evaluate(() => { go('ships'); S.pick.ship = S.wright.slot; render(); });
      await p.waitForTimeout(800);
      const red = await p.evaluate(() => [...document.querySelectorAll('.cell.overload')].map((c) => c.dataset.x + ',' + c.dataset.y + ':' + /Touches another/.test(c.title)));
      console.log('     red cells ' + red.join(' '));
      ok('the touching modules wear red lightning with the warning', red.length === 3 && red.every((x) => x.endsWith(':true')));
      await p.evaluate(() => go('shipwright')); await p.waitForSelector('[data-fl="opt"]'); await p.click('[data-fl="opt"]');
      const after2 = await p.evaluate(() => { const inv = g(g(ps(), 'ShipOwnership')[S.wright.slot], 'Inventory_TechOnly'); const sp = speedSlots(inv); return { pairs: touchingFlightCtl(inv).length, fc: sp.filter(isFlightCtl).map((x) => x.k + (x.charged ? '*' : '')), b: chargedBoost(sp), ids: slotsOf(inv).map((s) => str(idOf(s)).replace(/#.*/, '')).sort().join(), n: slotsOf(inv).length }; });
      console.log('     after Optimise ' + JSON.stringify(after2));
      ok('Optimise moves them apart, nothing lost', after2.pairs === 0 && after2.fc.length === 3 && after2.fc.every((k) => k.endsWith('*')) && after2.n === before.ids.split(',').length);
      ok('the warning is gone', !(await p.evaluate(() => !!document.querySelector('.sw-flight .fl-touch'))));
      await p.click('[data-fl="back"]'); await p.click('#dlgActs .btn.primary');
    }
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
