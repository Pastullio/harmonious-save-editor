// The traveller share-code page (dist/traveller-code.html, owner 2026-12-06): from a save dropped into the page it must
// make exactly the code DryDock's Traveller › Share makes from the same save. Builds a copy of the synthetic save with a
// traveller look (obfuscated keys, as real saves have), reads it in the page and in DryDock's browser build, compares.
// Usage: node test/e2e/test_travcode_page.js <dir with the synthetic fixture from test/make_fixture.py>
const { chromium } = require('/opt/npm-tools/node_modules/playwright');
const fs = require('fs'), path = require('path'), C = require('../../src/codec.js');
const FX = process.argv[2], fails = [], ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
const M = require('../../vendor/libnom/mapping_mbincompiler.json').Mapping, O = {};
for (const x of M) if (!(x.Value in O)) O[x.Value] = x.Key;
const obfJSON = (o) => JSON.stringify(o, null, 0).replace(/"([A-Za-z]+)":/g, (m, k) => (O[k] ? JSON.stringify(O[k]) + ':' : m));
(async () => {
  const save = C.readSave(fs.readFileSync(path.join(FX, 'save3.hg'))), root = save.json;
  const ccd = [{ CustomData: { DescriptorGroups: ['^HEAD_ASTBOT2', '^TORSO_VYK', '^LEGS_VYK'], PaletteID: '^', Colours: [
    { Palette: { Palette: '^SKIN', ColourAlt: '^PRIMARY' }, Colour: [0.0745, 0.4313, 0.8313, 1] },
    { Palette: { Palette: '^CLOTH', ColourAlt: '^ALTERNATIVE1' }, Colour: [0.9, 0.12, 0.3333333, 1] }],
    TextureOptions: [{ TextureOptionGroupName: '^ARMOUR', TextureOptionName: '^METAL' }] } }];
  const parsed = C.parseJSON(obfJSON({ v: ccd })).get('v');
  for (const ctxName of ['BaseContext', 'ExpeditionContext']) {
    const ctx = root.get(O[ctxName]); if (!(ctx instanceof Map)) continue;
    const ps = ctx.get(O.PlayerStateData); if (ps) ps.set(O.CharacterCustomisationData, ctxName === 'BaseContext' ? parsed : C.parseJSON(obfJSON({ v: [{ CustomData: { DescriptorGroups: ['^HEAD_GEK'], Colours: [], TextureOptions: [] } }] })).get('v'));
  }
  const out = path.join(FX, 'trav'); fs.mkdirSync(out, { recursive: true });
  const w = C.writeSave(save); fs.writeFileSync(path.join(out, 'save3.hg'), w.data); fs.copyFileSync(path.join(FX, 'mf_save3.hg'), path.join(out, 'mf_save3.hg'));
  fs.writeFileSync(path.join(out, 'notes.txt'), 'not a save');
  const b = await chromium.launch(), p = await b.newPage({ viewport: { width: 1280, height: 900 } }), errs = [];
  p.on('pageerror', (e) => errs.push(e.message));
  await p.goto('file://' + path.resolve(__dirname, '../../dist/traveller-code.html'));
  await p.waitForFunction(() => document.querySelector('#code').value.startsWith('HDT1:'));
  ok('opens on the example traveller with a code', /Example/.test(await p.textContent('#tag')));
  await p.setInputFiles('#file', path.join(out, 'notes.txt')); await p.waitForTimeout(300);
  ok('a file that isn\'t a save is refused plainly', /couldn't be read/.test(await p.textContent('#status')));
  await p.setInputFiles('#file', path.join(out, 'mf_save3.hg')); await p.waitForTimeout(200);
  ok('the mf_ file points at its save', /companion file/.test(await p.textContent('#status')));
  await p.setInputFiles('#file', [path.join(out, 'mf_save3.hg'), path.join(out, 'save3.hg')]);
  await p.waitForFunction(() => /Your traveller/.test(document.querySelector('#tag').textContent), null, { timeout: 15000 });
  const page = await p.evaluate(() => ({ code: document.querySelector('#code').value, name: document.querySelector('#name').textContent, facts: document.querySelector('#facts').textContent, dots: document.querySelectorAll('#dots i').length, ctx: !document.querySelector('#ctx').hidden }));
  console.log(page.name, '|', page.facts, '|', page.code.slice(0, 40) + '…');
  ok('reads the traveller: 3 parts, 2 colours, 1 finish', /3 parts · 2 colours · 1 finish/.test(page.facts) && page.dots === 2);
  ok('offers the expedition look too', page.ctx);
  // DryDock's own code for the same save
  const d = await b.newPage();
  await d.goto('file://' + path.resolve(__dirname, '../../dist/nms-save-editor.html'));
  await d.setInputFiles('#filePick', [path.join(out, 'save3.hg'), path.join(out, 'mf_save3.hg')]); await d.waitForSelector('#app:not(.hidden)');
  const app = await d.evaluate(async () => { const ctxSel = document.querySelector('#ctxSel'); if (ctxSel) { ctxSel.value = 'BaseContext'; ctxSel.dispatchEvent(new Event('change')); } return travCodeMake({ name: travellerName(), groups: travellerGroups(), look: travellerLook() }); });
  ok('the code is exactly the one DryDock makes', app === page.code);
  const back = await d.evaluate((c) => travCodeRead(c), page.code);
  ok('…and DryDock reads it back', back && back.groups.join() === '^HEAD_ASTBOT2,^TORSO_VYK,^LEGS_VYK' && back.look.c.length === 2 && back.look.t[0][1] === 'METAL');
  await p.click('#ctx button[data-c="ExpeditionContext"]'); await p.waitForTimeout(300);
  ok('switching to the expedition look changes the code', /1 part/.test(await p.textContent('#facts')) && (await p.inputValue('#code')) !== page.code);
  await p.setViewportSize({ width: 390, height: 800 }); await p.waitForTimeout(200);
  ok('no sideways scroll on a phone', await p.evaluate(() => document.documentElement.scrollWidth <= 391));
  await p.screenshot({ path: path.join(out, 'phone.png'), fullPage: true });
  await p.setViewportSize({ width: 1280, height: 900 }); await p.screenshot({ path: path.join(out, 'laptop.png') });
  ok('no page errors', errs.length === 0); if (errs.length) console.log(errs);
  await b.close(); console.log(fails.length ? `\n${fails.length} FAILED` : '\nALL PASS'); process.exit(fails.length ? 1 : 0);
})();
