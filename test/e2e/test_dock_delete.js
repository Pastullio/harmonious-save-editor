const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const { spawn } = require('child_process');
// Deleting from the Dock Yard (owner 2026-12-22, a row of flight-test copies to clear): the trash button on a grid card,
// Delete on the Cover Flow bar, and Select to delete for several at once; files move to Dock Yard\Deleted, linked folders stay.
// Usage: node test/e2e/test_dock_delete.js <fixture dir from test/make_fixture.py> <scratch dir>
const [FX, SP] = process.argv.slice(2); const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
(async () => {
  const cfg = path.join(SP, 'delcfg'), root = path.join(SP, 'delroot'), home = path.join(SP, 'delhome');
  for (const d of [cfg, root, home]) fs.rmSync(d, { recursive: true, force: true });
  fs.mkdirSync(path.join(root, 'st_76561198000000000'), { recursive: true });
  for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync(path.join(FX, f), path.join(root, 'st_76561198000000000', f));
  const linked = path.join(home, 'linked'); fs.mkdirSync(linked, { recursive: true }); fs.mkdirSync(path.join(home, 'Documents'), { recursive: true });
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', root, '-port', '48083'], { env: { ...process.env, HOME: home, XDG_CONFIG_HOME: cfg, HSE_BLENDER: '/nonexistent' } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1440, height: 1000 } });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  const storage = path.join(home, 'Documents', 'Harmonious Save Editor', 'Dock Yard', 'Ship storage');
  const names = () => fs.readdirSync(storage).filter((f) => /\.json$/.test(f)).sort();
  try {
    await p.goto(url); await p.evaluate(() => { localStorage.setItem('hse-cover-view', 'grid'); localStorage.setItem('hse-find-asked', '1'); });
    await p.waitForSelector('.slot-row'); await p.click('.slot-row'); await p.waitForSelector('#app:not(.hidden)');
    const text = await p.evaluate(() => { const s = toPlain(cloneJSON(ships()[0].s)); return C.stringifyJSON(new Map([['Harmonious', new Map([['kind', 'ship']])], ['Ship', s]]), '  '); });
    await p.evaluate(() => go('library')); await p.waitForSelector('#libSelect');
    for (const n of ['Test A', 'Test B', 'Test C', 'Test D']) await p.evaluate(async ([n, t]) => { const m = C.parseJSON(t); g(m, 'Ship').set('Name', n); await ShipLib.add('library', n.replace(' ', '_') + '.ship.json', new TextEncoder().encode(C.stringifyJSON(m, '  '))); }, [n, text]);
    fs.writeFileSync(path.join(linked, 'Linked one.ship.json'), text.replace(/"Name": "[^"]*"/, '"Name": "Linked one"'));
    await p.evaluate(async (d) => { await api('/api/ships/folders', { method: 'POST', body: JSON.stringify({ add: d }) }); S.shipLib.src = 'all'; render(); }, linked);
    await p.waitForFunction(() => document.querySelectorAll('.lib-card').length >= 5, null, { timeout: 15000 });
    ok('four ships in Ship storage', names().length === 4);
    ok('linked ships have no delete button', await p.evaluate(() => { const c = [...document.querySelectorAll('.lib-card')].find((c) => /Linked one/.test(c.textContent)); return c && !c.querySelector('.lib-del'); }));
    // one with the card's trash button
    const card = p.locator('.lib-card', { hasText: 'Test A' }); await card.hover(); await card.locator('.lib-del').click();
    await p.waitForFunction(() => document.querySelector('#dlg').open);
    ok('it asks first and says where it goes', /Deleted/.test(await p.textContent('#dlgBody')));
    await p.click('#dlgActs button:has-text("Delete")'); await p.waitForTimeout(1200);
    ok('the card deletes one', names().join() === 'Test_B.ship.json,Test_C.ship.json,Test_D.ship.json');
    const del = path.join(home, 'Documents', 'Harmonious Save Editor', 'Dock Yard', 'Deleted');
    const inDel = () => fs.readdirSync(del, { recursive: true }).filter((f) => /\.json$/.test(f));
    ok('it is in the Deleted folder', inDel().some((f) => /Test_A/.test(f)));
    // several with Select to delete
    await p.click('#libSelect'); await p.waitForSelector('.dy-pickbar:not([hidden])');
    await p.locator('.lib-card', { hasText: 'Test B' }).click(); await p.locator('.lib-card', { hasText: 'Test C' }).click();
    await p.locator('.lib-card', { hasText: 'Linked one' }).click();
    ok('picking counts only deletable ships', /2 ships picked/.test(await p.textContent('.dy-pickbar')));
    await p.screenshot({ path: path.join(SP, 'dock-delete-pick.png') });
    await p.click('.dy-pickbar [data-pk=del]'); await p.waitForFunction(() => document.querySelector('#dlg').open);
    ok('the dialog names two ships', /2 ships/.test(await p.textContent('#dlgTitle')));
    await p.click('#dlgActs button:has-text("Delete")'); await p.waitForTimeout(1500);
    ok('Select deletes the picked ones', names().join() === 'Test_D.ship.json');
    ok('picking ends after deleting', await p.evaluate(() => !S.shipLib.picking && document.querySelector('.dy-pickbar').hidden));
    ok('the linked file stays', fs.existsSync(path.join(linked, 'Linked one.ship.json')));
    // the corner box starts picking by itself, and deleting keeps the page where it was (owner 2026-12-22)
    for (let k = 0; k < 24; k++) await p.evaluate(async ([n, t]) => { const m = C.parseJSON(t); g(m, 'Ship').set('Name', n); await ShipLib.add('library', n.replace(' ', '_') + '.ship.json', new TextEncoder().encode(C.stringifyJSON(m, '  '))); }, ['More ' + String(k).padStart(2, '0'), text]);
    await p.evaluate(() => { S.shipLib.src = 'library'; render(); });
    await p.waitForFunction(() => document.querySelectorAll('.lib-card').length >= 25, null, { timeout: 15000 });
    const low = p.locator('.lib-card', { hasText: 'More 20' }); await low.scrollIntoViewIfNeeded(); await low.hover();
    const before = await p.evaluate(() => $('#main').scrollTop || window.scrollY);
    ok('the page is scrolled down', before > 300);
    await low.locator('.lib-pick').click();
    ok('the corner box picks without Select to delete', await p.evaluate(() => S.shipLib.picking && S.shipLib.picking.size === 1 && !document.querySelector('.dy-pickbar').hidden && /1 ship picked/.test(document.querySelector('.dy-pickbar').textContent)));
    const mid = await p.evaluate(() => $('#main').scrollTop || window.scrollY);
    await p.locator('.lib-card', { hasText: 'More 21' }).click();
    ok('then a click on a card picks it too', /2 ships picked/.test(await p.textContent('.dy-pickbar')));
    console.log('    scroll', before, mid); ok('picking does not move the page', Math.abs(mid - before) < 5);
    await p.click('.dy-pickbar [data-pk=del]'); await p.waitForFunction(() => document.querySelector('#dlg').open); await p.click('#dlgActs button:has-text("Delete")');
    await p.waitForFunction(() => !/More 20/.test(document.querySelector('.lib-grid').textContent), null, { timeout: 8000 });
    const after = await p.evaluate(() => $('#main').scrollTop || window.scrollY);
    console.log('    after', after); ok('deleting several keeps the page where it was', Math.abs(after - before) < 300 && after > 300);
    const c22 = p.locator('.lib-card', { hasText: 'More 22' }); await c22.hover(); const b2 = await p.evaluate(() => $('#main').scrollTop || window.scrollY);
    await c22.locator('.lib-del').click(); await p.waitForFunction(() => document.querySelector('#dlg').open); await p.click('#dlgActs button:has-text("Delete")');
    await p.waitForFunction(() => !/More 22/.test(document.querySelector('.lib-grid').textContent), null, { timeout: 8000 });
    const a2 = await p.evaluate(() => $('#main').scrollTop || window.scrollY);
    ok('the trash button keeps the page where it was', Math.abs(a2 - b2) < 300 && a2 > 300);
    const tabsTxt = await p.textContent('.dy-tabs'); console.log('    tabs', tabsTxt.replace(/\s+/g, ' ').slice(0, 200)); ok('the count follows', /2[0-9] ships/.test(tabsTxt));
    await p.screenshot({ path: path.join(SP, 'dock-delete-scroll.png') });
    for (const f of names()) if (/^More/.test(f)) await p.evaluate(async (f) => { const fs0 = await ShipLib.files(); const x = fs0.find((y) => y.path === f); if (x) await api(ShipLib.url(x), { method: 'DELETE' }); }, f);
    // Cover Flow's bar
    await p.evaluate(() => { localStorage.setItem('hse-cover-view', 'flow'); S.shipLib.src = 'library'; render(); });
    await p.waitForSelector('.dy-acts [data-da=del]', { timeout: 10000 }); await p.click('.dy-acts [data-da=del]');
    await p.waitForFunction(() => document.querySelector('#dlg').open); await p.click('#dlgActs button:has-text("Delete")'); await p.waitForTimeout(1200);
    ok('Cover Flow\'s Delete works', names().length === 0);
    ok('no page errors', !errs.length); if (errs.length) console.log(errs);
  } catch (e) { console.log(e); fails.push('crash'); }
  await b.close(); proc.kill();
  console.log(fails.length ? 'FAILED: ' + fails.join(', ') : 'ALL PASS'); process.exit(fails.length ? 1 : 0);
})();
