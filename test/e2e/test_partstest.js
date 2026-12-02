const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path');
// Working out the multi-tool parts rule (owner 2026-12-02): the parts test writes the chosen parts into two new copies
// (DescriptorGroups as part IDs and as node names), examples checked in the game are kept and go in the developer zip,
// and Build a weapon can fill the empty slots with test seeds. Browser build, synthetic fixture.
// Usage: node test/e2e/test_partstest.js <dir with the synthetic fixture from test/make_fixture.py>   (SHOTS=<dir> for pictures)
const FX = process.argv[2]; const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
(async () => {
  const b = await chromium.launch(); const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, permissions: ['clipboard-read', 'clipboard-write'] }); const p = await ctx.newPage();
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  await p.goto('file://' + path.resolve(__dirname, '../../dist/nms-save-editor.html'));
  await p.setInputFiles('#filePick', [path.join(FX, 'save3.hg'), path.join(FX, 'mf_save3.hg')]); await p.waitForSelector('#app:not(.hidden)');
  await p.evaluate(() => {
    const tool = (name, file, seed, cls, tech) => fromPlain(C.parseJSON(JSON.stringify({ Layout: { Slots: 24, Seed: [true, '0x1'], Level: 1 },
      Store: { Slots: tech.map((id, k) => ({ Type: { InventoryType: 'Technology' }, Id: id, Amount: 100, MaxAmount: 100, DamageFactor: 0, FullyInstalled: true, AddedAutomatically: false, Index: { X: k, Y: 0 } })),
        ValidSlotIndices: Array.from({ length: 24 }, (_, k) => ({ X: k % 8, Y: Math.floor(k / 8) })), Class: { InventoryClass: cls }, SubstanceMaxStorageMultiplier: 1, ProductMaxStorageMultiplier: 1, BaseStatValues: [], SpecialSlots: [], Width: 8, Height: 3, IsCool: false, Name: '', Version: 1 },
      Seed: [true, seed], Name: name, Resource: { Filename: file, Seed: [true, seed], AltId: '', ProceduralTexture: { Samplers: [] } }, CustomisationData: { DescriptorGroups: [], PaletteID: '', Colours: [], TextureOptions: [], MaterialGroups: [] }, UseLegacyColours: false, IsLarge: false, PrimaryMode: 'BOLT', SecondaryMode: 'NONE' })));
    const W = 'MODELS/COMMON/WEAPONS/MULTITOOL/';
    const a = tool('Old Reliable', W + 'MULTITOOL.SCENE.MBIN', '0xABCDEF0123456789', 'A', ['^LASER', '^BOLT', '^SCAN1']), c = tool('Crown', W + 'ROYALMULTITOOL.SCENE.MBIN', '0x1122334455667788', 'S', ['^LASER']);
    set(ps(), 'Multitools', [a, c, blankEntity(a), blankEntity(a), blankEntity(a), blankEntity(a)]); set(ps(), 'ActiveMultioolIndex', N(0));
  });
  // the parts test, as Choose parts' "Test in the game…" calls it
  const rows = [{ g: { group: '_MultiTool' }, cur: 'Alt' }, { g: { group: '_Alt' }, cur: 'Pristine' }, { g: { group: '_PBarrel' }, cur: '2' }];
  await p.evaluate((rows) => { const it = coverItems().find((x) => x.kind === 'tool' && x.i === 0); partsTest(it, rows, { _MultiTool: 'Alt', _Alt: 'Pristine', _PBarrel: '2' }); }, rows);
  await p.waitForSelector('#dlg[open]'); ok('the test explains what to look for', /Parts test A/.test(await p.textContent('#dlgBody')) && /starter multi-tool/.test(await p.textContent('#dlgBody')));
  await p.click('#dlgActs .btn.primary'); await p.waitForTimeout(300);
  const t = await p.evaluate(() => { const L = g(ps(), 'Multitools'); return [2, 3].map((k) => ({ name: str(g(L[k], 'Name')), seed: str(g(L[k], 'Seed')[1]), dg: (g(L[k], 'CustomisationData', 'DescriptorGroups') || []).map(str), file: str(g(L[k], 'Resource', 'Filename')) })).concat([{ orig: (g(L[0], 'CustomisationData', 'DescriptorGroups') || []).length, n: tools().length, dirty: S.dirty }]); });
  console.log(JSON.stringify(t));
  ok('Parts test A names the parts by ID', t[0].name === 'Parts test A' && t[0].dg.join() === '^_MULTITOOL_ALT,^_ALT_PRISTINE,^_PBARREL_2' && /\/MULTITOOL\.SCENE/.test(t[0].file));
  ok('Parts test B names them by node name', t[1].name === 'Parts test B' && t[1].dg.join() === '^_MultiTool_Alt,^_Alt_Pristine,^_PBarrel_2');
  ok('…both on new seeds, the original untouched, unsaved changes', t[0].seed !== '0xABCDEF0123456789' && t[1].seed !== t[0].seed && t[2].orig === 0 && t[2].n === 4 && t[2].dirty);
  // examples checked in the game
  const log = await p.evaluate(() => { const it = coverItems().find((x) => x.kind === 'tool' && x.i === 0); toolSeedRecord(it, { _MultiTool: 'Normal' }); toolSeedRecord(it, { _MultiTool: 'Alt' }); const a = toolSeedLog(); toolSeedRecord(it, null); return { a, b: toolSeedLog() }; });
  ok('an example is kept once per seed, and can be taken back', log.a.length === 1 && log.a[0].picks._MultiTool === 'Alt' && log.a[0].seed === '0xABCDEF0123456789' && log.b.length === 0);
  // Build a weapon: fill the empty slots with test seeds
  await p.evaluate(() => { addToolDialog(); }); await p.waitForSelector('[data-tab="weapon"]'); await p.click('[data-tab="weapon"]');
  await p.click('.bw-lab summary'); const lbl = await p.textContent('#bwFill'); await p.click('#bwFill'); await p.waitForTimeout(300);
  const f = await p.evaluate(() => g(ps(), 'Multitools').map((x) => [str(g(x, 'Name')), str((g(x, 'Seed') || [])[1])]));
  console.log(lbl, JSON.stringify(f));
  ok('Fill offers the two empty slots and fills them with distinct test seeds', /Fill 2 empty slots/.test(lbl) && f[4][0] === 'Seed test 1' && f[5][0] === 'Seed test 2' && f[4][1] !== f[5][1] && /^0x[0-9A-F]+$/.test(f[4][1]));
  ok('no page errors', errs.length === 0); if (errs.length) console.log(errs);
  await b.close(); console.log(fails.length ? `\n${fails.length} FAILED` : '\nALL PASS'); process.exit(fails.length ? 1 : 0);
})();
