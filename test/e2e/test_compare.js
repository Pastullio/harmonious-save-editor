const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const { spawn } = require('child_process');
// Compare versions in the Dock Yard (owner 2026-12-29): change a ship (name, a stat, technology moved, added and
// supercharged; a corvette's parts), Save to game so the Hangar keeps a second version, then Compare versions.
// Usage: node test/e2e/test_compare.js <fixture dir with save3.hg pair> <scratch dir> [screenshot dir]
const FX = process.argv[2], SP = process.argv[3], SHOTS = process.argv[4]; const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
(async () => {
  const cfg = path.join(SP, 'cmpcfg'), root = path.join(SP, 'cmproot'), home = path.join(SP, 'cmphome'), acct = path.join(root, 'st_76561198000000000');
  for (const d of [cfg, root, home]) fs.rmSync(d, { recursive: true, force: true });
  fs.mkdirSync(acct, { recursive: true }); fs.mkdirSync(path.join(home, 'Documents'), { recursive: true });
  for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync(path.join(FX, f), path.join(acct, f));
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', root, '-port', '48075'], { env: { ...process.env, HOME: home, XDG_CONFIG_HOME: cfg, HSE_BLENDER: '/nonexistent', HSE_GAME: '/nonexistent' } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch();
  try {
    const q = await (await b.newContext({ viewport: { width: 1400, height: 950 } })).newPage(); const errs = []; q.on('pageerror', (e) => errs.push(e.message));
    await q.goto(url); await q.evaluate(() => { localStorage.setItem('hse-find-asked', '1'); localStorage.setItem('hse-cover-view', 'grid'); });
    await q.waitForSelector('.slot-row'); await q.click('.slot-row'); await q.waitForSelector('#app:not(.hidden)');
    const hangar = path.join(home, 'Documents', 'Harmonious Save Editor', 'Dock Yard', 'Hangar');
    for (let t = 0; t < 60 && !(fs.existsSync(hangar) && fs.readdirSync(hangar).length); t++) await q.waitForTimeout(500);
    await q.waitForTimeout(1500);
    const n0 = fs.readdirSync(hangar).length;
    // the first starship with technology, and a corvette if there is one
    const pick = await q.evaluate(() => {
      const techInv = (s) => slotsOf(g(s, 'Inventory_TechOnly')).length ? 'Inventory_TechOnly' : 'Inventory';
      const list = ships().map(({ s, i }) => ({ i, tech: slotsOf(g(s, techInv(s))).filter((x) => str(g(x, 'Type', 'InventoryType')) === 'Technology').length, build: !!shipBuild(i) }));
      const st = list.find((x) => x.tech >= 3 && !x.build), cv = list.find((x) => x.build && g(shipBuild(x.i), 'Objects').length > 3);
      return { st: st && st.i, cv: cv && cv.i };
    });
    console.log('     ships', JSON.stringify(pick));
    const change = await q.evaluate(({ st, cv }) => {
      const out = {};
      const s = g(ps(), 'ShipOwnership')[st]; out.oldName = str(g(s, 'Name')); set(s, 'Name', 'Compared ship');
      const inv = g(s, slotsOf(g(s, 'Inventory_TechOnly')).length ? 'Inventory_TechOnly' : 'Inventory'), sl = slotsOf(inv).filter((x) => str(g(x, 'Type', 'InventoryType')) === 'Technology');
      // move the first module to an empty place, supercharge the second
      const used = new Set(slotsOf(inv).map((x) => num(g(x, 'Index', 'X')) + ',' + num(g(x, 'Index', 'Y'))));
      const free = (g(inv, 'ValidSlotIndices') || []).map((v) => num(g(v, 'X')) + ',' + num(g(v, 'Y'))).find((k) => !used.has(k));
      out.moved = idOf(sl[0]); const [fx, fy] = free.split(',').map(Number); set(g(sl[0], 'Index'), 'X', N(fx)); set(g(sl[0], 'Index'), 'Y', N(fy));
      if (!Array.isArray(g(inv, 'SpecialSlots'))) set(inv, 'SpecialSlots', []);
      out.chargedN = setCharged(inv, [num(g(sl[1], 'Index', 'X')) + ',' + num(g(sl[1], 'Index', 'Y'))], true); out.charged = idOf(sl[1]);
      // remove the third
      out.removed = idOf(sl[2]); g(inv, 'Slots').splice(g(inv, 'Slots').indexOf(sl[2]), 1);
      const e = (g(g(s, 'Inventory'), 'BaseStatValues') || []).find((x) => str(g(x, 'BaseStatID')) === '^SHIP_AGILE'); if (e) { set(e, 'Value', FL(42)); out.agile = true; }
      if (cv != null) { const objs = g(shipBuild(cv), 'Objects'); objs.push(cloneJSON(objs[0])); const p0 = g(objs[1], 'Position'); p0[0] = N(num(p0[0]) + 7); out.cvName = str(g(g(ps(), 'ShipOwnership')[cv], 'Name')); out.cvPart = str(g(objs[1], 'ObjectID')); }
      markDirty(); return out;
    }, pick);
    console.log('     ' + JSON.stringify(change));
    await q.click('#saveBtn'); await q.waitForSelector('#dlg[open]'); await q.click('#dlgActs .btn.primary'); await q.waitForFunction(() => !S.dirty);
    for (let t = 0; t < 40 && fs.readdirSync(hangar).length < n0 + 1 + (pick.cv != null); t++) await q.waitForTimeout(500);
    ok('the Hangar kept the new versions', fs.readdirSync(hangar).length >= n0 + 1 + (pick.cv != null));
    await q.evaluate(() => go('library')); await q.waitForSelector('.dy-tabs [data-v="garage"]'); await q.click('.dy-tabs [data-v="garage"]'); await q.waitForTimeout(1200);
    const open = async (re) => { for (const c of await q.$$('.lib-card')) if (re.test(await c.textContent())) { await c.click(); return true; } return false; };
    ok('the changed ship has two versions', await open(/Compared ship.*2 versions/s));
    await q.waitForSelector('#dlg[open] .ld-vers [data-ld="compare"]');
    await q.click('[data-ld="compare"]'); await q.waitForSelector('#cmpBody .cmp-sum');
    const txt = (await q.textContent('#cmpBody')).replace(/\s+/g, ' ');
    console.log('     ' + txt.slice(0, 400));
    if (SHOTS) await q.screenshot({ path: path.join(SHOTS, 'compare.png') });
    ok('the name change is shown', txt.includes(change.oldName) && txt.includes('Compared ship'));
    ok('technology changes are listed', /moved/.test(txt) && (!change.chargedN || /supercharged/.test(txt)) && /SHIPJUMP1|Pulse/.test(txt));
    ok('the stat change is shown', !change.agile || /Maneuverability.*42/.test(txt));
    // swapping the two pickers the other way round still compares older to newer
    await q.selectOption('#cmpA', '1'); await q.selectOption('#cmpB', '0'); await q.waitForTimeout(400);
    ok('either order compares older to newer', (await q.textContent('#cmpBody')).includes('Compared ship'));
    await q.click('#dlgActs .btn.ghost'); await q.waitForSelector('#dlg[open] .lib-detail');
    ok('Back to the ship goes back to its card', true);
    await q.click('#dlgX'); await q.waitForFunction(() => !$('#dlg').open);
    if (change.cvName) {
      ok('the corvette has two versions', await open(new RegExp(change.cvName.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '.*2 versions', 's')));
      await q.waitForSelector('[data-ld="compare"]'); await q.click('[data-ld="compare"]'); await q.waitForSelector('#cmpBody .cmp-sum');
      const ct = (await q.textContent('#cmpBody')).replace(/\s+/g, ' '); console.log('     ' + ct.slice(0, 300));
      ok('the corvette\'s parts are compared', /Corvette parts/.test(ct) && /\+1/.test(ct) && /moved/.test(ct));
      if (SHOTS) await q.screenshot({ path: path.join(SHOTS, 'compare-corvette.png') });
    }
    // a corvette's parts, on two made-up builds: one added, one moved, one removed
    const pd = await q.evaluate(() => {
      const part = (id, x) => mapOf({ Timestamp: N(1), ObjectID: '^' + id, UserData: N(0), Position: [N(x), N(0), N(0)], Up: [N(0), N(1), N(0)], At: [N(0), N(0), N(1)] });
      const older = { objects: [part('B_COK_A', 0), part('B_HAB_A', 5), part('B_HAB_A', 10), part('B_GEN_0', 15)] };
      const newer = { objects: [part('B_COK_A', 0), part('B_HAB_A', 5), part('B_HAB_A', 12), part('B_TRU_A', 20), part('B_TRU_A', 25)] };
      newer.objects[0].set('Timestamp', N(99));   // a new time stamp alone isn't a change
      const d = shipDiff(newer, older); return { a: d.parts.a, b: d.parts.b, rows: d.parts.rows.map((r) => [r.id, r.added, r.removed, r.moved]), html: shipDiffHtml(d) };
    });
    console.log('     ' + JSON.stringify(pd.rows));
    const row = (id) => (pd.rows.find((r) => r[0] === id) || []).slice(1).join();
    ok('parts: counts', pd.a === 5 && pd.b === 4);
    ok('parts: two added, one removed, one moved, time stamps ignored', row('B_TRU_A') === '2,0,0' && row('B_GEN_0') === '0,1,0' && row('B_HAB_A') === '0,0,1' && !row('B_COK_A'));
    ok('parts: drawn', /Corvette parts/.test(pd.html) && /\+2/.test(pd.html));
    ok('no page errors', errs.length === 0); if (errs.length) console.log(errs);
  } catch (e) { fails.push(String(e)); console.log(e); }
  await b.close(); proc.kill();
  console.log(fails.length ? 'FAILED: ' + fails.length : 'ALL PASS'); process.exit(fails.length ? 1 : 0);
})();
