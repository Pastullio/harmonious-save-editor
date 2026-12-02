const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path');
// Working out the multi-tool parts rule (owner 2026-12-02): partsTest (no longer offered) writes the chosen parts into two new copies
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
  // examples checked in the game
  const log = await p.evaluate(() => { const it = coverItems().find((x) => x.kind === 'tool' && x.i === 0); toolSeedRecord(it, { _MultiTool: 'Normal' }); toolSeedRecord(it, { _MultiTool: 'Alt' }); const a = toolSeedLog(); toolSeedRecord(it, null); return { a, b: toolSeedLog() }; });
  ok('an example is kept once per seed, and can be taken back', log.a.length === 1 && log.a[0].picks._MultiTool === 'Alt' && log.a[0].seed === '0xABCDEF0123456789' && log.b.length === 0);
  // Build a weapon: fill the empty slots with test seeds
  await p.evaluate(() => { addToolDialog(); }); await p.waitForSelector('[data-tab="weapon"]'); await p.click('[data-tab="weapon"]');
  await p.click('.bw-lab summary'); const lbl = await p.textContent('#bwFill'); await p.click('#bwFill'); await p.waitForTimeout(300);
  const f = await p.evaluate(() => g(ps(), 'Multitools').map((x) => [str(g(x, 'Name')), str((g(x, 'Seed') || [])[1])]));
  console.log(lbl, JSON.stringify(f));
  ok('Fill offers the four empty slots and fills them with distinct test seeds', /Fill 4 empty slots/.test(lbl) && f.slice(2).map((x) => x[0]).join() === 'Seed test 1,Seed test 2,Seed test 3,Seed test 4' && new Set(f.slice(2).map((x) => x[1])).size === 4 && /^0x[0-9A-F]+$/.test(f[2][1]));
  ok('no page errors', errs.length === 0); if (errs.length) console.log(errs);
  await b.close(); console.log(fails.length ? `\n${fails.length} FAILED` : '\nALL PASS'); process.exit(fails.length ? 1 : 0);
})();
