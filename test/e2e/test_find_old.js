const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const { spawn } = require('child_process');
// Old ship and multi-tool files from other editors (owner 2026-12-08: Goatfungus's .sh0 ships and .wp0 multi-tools in
// OneDrive\Desktop\…\exported): the Dock Yard asks once on the first visit, finds the folder, links it, the .sh0 ship shows
// and loads into the save; Add a multi-tool lists the found .wp0 and adds it.
// Usage: node test/e2e/test_find_old.js <fixture dir from test/make_fixture.py> <scratch dir>
const [FX, SP] = process.argv.slice(2); const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
(async () => {
  const cfg = path.join(SP, 'findcfg'), root = path.join(SP, 'findroot'), home = path.join(SP, 'findhome');
  for (const d of [cfg, root, home]) fs.rmSync(d, { recursive: true, force: true });
  fs.mkdirSync(path.join(root, 'st_76561198000000000'), { recursive: true });
  for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync(path.join(FX, f), path.join(root, 'st_76561198000000000', f));
  const exported = path.join(home, 'OneDrive', 'Desktop', 'Images WIP Art', 'Artworks', 'NMS', 'exported'); fs.mkdirSync(exported, { recursive: true });
  fs.mkdirSync(path.join(home, 'Documents'), { recursive: true });
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', root, '-port', '48061'], { env: { ...process.env, HOME: home, XDG_CONFIG_HOME: cfg, HSE_BLENDER: '/nonexistent' } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1440, height: 1000 } });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  try {
    await p.goto(url); await p.evaluate(() => localStorage.setItem('hse-cover-view', 'grid'));
    await p.waitForSelector('.slot-row'); await p.click('.slot-row'); await p.waitForSelector('#app:not(.hidden)');
    // the files, written like another editor would: a ship entry with plain keys (.sh0), a multi-tool wrapped in an object (.wp0)
    const made = await p.evaluate(() => {
      const s = ships()[0].s, ship = toPlain(cloneJSON(s)); ship.set('Name', 'Blade of Achiles');
      const tool = C.parseJSON(JSON.stringify({ Layout: { Slots: 24, Seed: [true, '0x1'], Level: 1 }, Store: { Slots: [], ValidSlotIndices: [], Class: { InventoryClass: 'S' }, SubstanceMaxStorageMultiplier: 1, ProductMaxStorageMultiplier: 1, BaseStatValues: [], SpecialSlots: [], Width: 8, Height: 3, IsCool: false, Name: '', Version: 1 },
        Seed: [true, '0x5A5A5A5A5A5A5A5A'], Name: 'Aphrodite Pistol', Resource: { Filename: 'MODELS/COMMON/WEAPONS/MULTITOOL/MULTITOOL.SCENE.MBIN', Seed: [false, '0x0'], AltId: '', ProceduralTexture: { Samplers: [] } }, UseLegacyColours: false, IsLarge: false, PrimaryMode: 'BOLT', SecondaryMode: 'NONE' }));
      // the fixture has no multi-tools: give it two empty slots shaped like the tool
      set(ps(), 'Multitools', [blankEntity(fromPlain(tool)), blankEntity(fromPlain(tool))]);
      return { sh0: C.stringifyJSON(ship, '  '), wp0: C.stringifyJSON(new Map([['Multitool', tool]]), '  '), ships: ships().length };
    });
    fs.writeFileSync(path.join(exported, 'Blade_of_Achiles.sh0'), made.sh0);
    fs.writeFileSync(path.join(exported, 'Aphrodites_Pleasure.wp0'), made.wp0);
    fs.writeFileSync(path.join(exported, 'notes.txt'), 'not a ship');
    // first visit: asked once
    await p.evaluate(() => go('library'));
    await p.waitForFunction(() => document.querySelector('#dlg').open && /old ship files/.test(document.querySelector('#dlgTitle').textContent), null, { timeout: 8000 });
    ok('the first visit to the Dock Yard asks before looking', /only reads file names/.test(await p.textContent('#dlgBody')));
    await p.click('#dlgActs button:has-text("Look for them")');
    await p.waitForFunction(() => document.querySelector('#dlg').open && /Found these/.test(document.querySelector('#dlgTitle').textContent), null, { timeout: 25000 });
    const body = await p.textContent('#dlgBody');
    ok('it finds the exported folder with a ship and a multi-tool', body.includes('exported') && /1 ship/.test(body) && /1 multi-tool/.test(body));
    ok('the folder is ticked', await p.isChecked('[data-f="0"]'));
    await p.click('#dlgActs button:has-text("Link the ticked")');
    await p.waitForFunction(() => !document.querySelector('#dlg').open);
    const folders = await p.evaluate(async () => (await (await api('/api/ships/folders')).json()).folders);
    ok('the folder is linked to the Dock Yard', folders.length === 1 && folders[0] === exported);
    await p.waitForFunction(() => /Blade of Achiles/.test(document.querySelector('#main').textContent), null, { timeout: 15000 });
    ok('the .sh0 ship shows in the Dock Yard', true);
    const sum = await p.evaluate(async () => { const fs0 = await ShipLib.files(), f = fs0.find((x) => /\.sh0$/.test(x.path)); const pp = await ShipLib.load(f); return { fmt: pp.format, err: pp.error || '', name: str(g(pp.ship, 'Name')) }; });
    ok('it reads as a Goatfungus ship', sum.fmt === 'Goatfungus ship' && !sum.err && sum.name === 'Blade of Achiles');
    // asked only once
    await p.evaluate(() => go('overview')); await p.evaluate(() => go('library')); await p.waitForTimeout(1500);
    ok('the second visit does not ask again', !(await p.evaluate(() => document.querySelector('#dlg').open)));
    // load it into the save
    await p.evaluate(async () => { const fs0 = await ShipLib.files(), f = fs0.find((x) => /\.sh0$/.test(x.path)), pp = await ShipLib.load(f); window.__put = putShipInSave(pp, shipSummary(pp, f.path)); });
    await p.waitForSelector('#putSlot'); await p.click('#dlgActs button:has-text("Load it here")'); await p.evaluate(() => window.__put);
    console.log('     ships', await p.evaluate(() => ships().map(({ s, i }) => i + ':' + str(g(s, 'Name'))).join(', ')), made.ships);
    ok('the ship goes into the save', await p.evaluate((n) => ships().some(({ s }) => str(g(s, 'Name')) === 'Blade of Achiles'), made.ships));
    // the multi-tool through Add a multi-tool
    await p.evaluate(() => { go('tools'); addToolDialog(); });
    await p.waitForSelector('[data-tab="copy"]'); await p.click('[data-tab="copy"]');
    ok('Add a multi-tool lists the found .wp0', /Aphrodites Pleasure/.test(await p.textContent('#atFound')));
    await p.click('[data-found="0"]');
    await p.waitForFunction(() => !document.querySelector('#dlg').open);
    const t = await p.evaluate(() => tools().map(({ s }) => ({ n: str(g(s, 'Name')), cls: str(g(s, 'Store', 'Class', 'InventoryClass')), seed: str((g(s, 'Seed') || [])[1]) })));
    ok('the multi-tool is added as it was (name, class, seed)', t.length === 1 && t[0].n === 'Aphrodite Pistol' && t[0].cls === 'S' && t[0].seed === '0x5A5A5A5A5A5A5A5A');
    const bad = await p.evaluate(() => [readToolFile('{"x": 1}').error, readToolFile('not json').error]);
    ok('a file without a multi-tool is refused with a plain reason', /No multi-tool found/.test(bad[0]) && /isn't JSON/.test(bad[1]));
    const refused = await p.evaluate(async () => (await api('/api/ships/find?path=' + encodeURIComponent('/etc/passwd'))).status).catch((e) => String(e.message));
    ok('the file route only hands out .sh0 and .wp0 files', refused !== 200);
    ok('no page errors', !errs.length); if (errs.length) console.log(errs);
  } catch (e) { console.log(e); fails.push('crashed'); }
  await b.close(); proc.kill();
  console.log(fails.length ? `${fails.length} FAILED` : 'ALL PASS'); process.exit(fails.length ? 1 : 0);
})();
