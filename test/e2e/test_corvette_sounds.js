const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const { spawn } = require('child_process');
// Build check's "Parts that make sounds" (owner 2026-12-17) through the app, on a save with corvettes and an archive
// holding those parts' files (the owner's "Corvette files for the developer" zip packed with test/make_test_paks.py;
// never committed). Usage: node test/e2e/test_corvette_sounds.js <folder with save.hg + mf_save.hg> <PCBANKS> <scratch>
const [FX, BANKS, SP] = process.argv.slice(2); const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
(async () => {
  const S2 = path.resolve(SP), cfg = path.join(S2, 'sdcfg'), root = path.join(S2, 'sdroot'), home = path.join(S2, 'sdhome');
  const game = path.join(S2, 'sdgame'); for (const d of [cfg, root, home, game]) fs.rmSync(d, { recursive: true, force: true });
  fs.mkdirSync(path.join(game, 'PCBANKS'), { recursive: true }); for (const f of fs.readdirSync(BANKS)) fs.copyFileSync(path.join(BANKS, f), path.join(game, 'PCBANKS', f));
  fs.mkdirSync(path.join(root, 'st_1'), { recursive: true }); fs.mkdirSync(path.join(home, 'Documents'), { recursive: true });
  for (const f of fs.readdirSync(FX).filter((x) => x.endsWith('.hg'))) fs.copyFileSync(path.join(FX, f), path.join(root, 'st_1', f));
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', root, '-port', '48079'], { env: { ...process.env, HOME: home, XDG_CONFIG_HOME: cfg, HSE_BLENDER: '/nonexistent', HSE_GAME: path.join(game, 'PCBANKS') } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1400, height: 1000 } });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  try {
    await p.addInitScript(() => { localStorage.setItem('hse-find-asked', '1'); localStorage.setItem('hse-folds', JSON.stringify({ 'bc-sound': true, 'bc-size': true, 'bc-cost': true, 'bc-rules': true })); });
    await p.goto(url);
    await p.waitForSelector('.slot-row'); await p.click('.slot-row'); await p.waitForSelector('#app:not(.hidden)');
    await p.evaluate(() => go('shipwright'));
    // the corvette with the most sound parts
    const slots = await p.evaluate(() => [...document.querySelectorAll('.sw-corv')].map((x) => +x.dataset.i));
    let best = null;
    for (const i of slots) {
      await p.evaluate((i) => { S.wright.slot = i; render(); }, i);
      await p.waitForSelector('.sw-sound .sw-sndhead, .sw-sound p', { timeout: 20000 });
      await p.waitForFunction(() => !/Looking for/.test(document.querySelector('.sw-sound').textContent), null, { timeout: 20000 });
      const n = await p.evaluate(() => document.querySelectorAll('.sw-sndchip').length);
      if (!best || n > best.n) best = { i, n };
    }
    await p.evaluate((i) => { S.wright.slot = i; render(); }, best.i);
    await p.waitForFunction(() => document.querySelectorAll('.sw-sndchip').length > 0, null, { timeout: 20000 });
    const txt = await p.evaluate(() => document.querySelector('.sw-sound').innerText);
    console.log('     ' + txt.replace(/\n+/g, ' / '));
    ok('Build check lists parts that make sounds', best.n > 0 && /All the time/.test(txt));
    await p.locator('.sw-health').screenshot({ path: path.join(SP, 'sw-sounds.png') });
    // Size and handling, Frame cost (owner 2026-12-20): one line each, details on a click
    await p.waitForFunction(() => !/Measuring/.test(document.querySelector('.sw-size .bc-sum').textContent) && !/Measuring/.test(document.querySelector('.sw-cost .bc-sum').textContent), null, { timeout: 30000 });
    const sz = await p.evaluate(() => ({ sum: document.querySelector('.sw-size .bc-sum').textContent, body: document.querySelector('.sw-size .bc-body').innerText, cost: document.querySelector('.sw-cost .bc-sum').textContent, costRows: document.querySelectorAll('.sw-cost .bc-list li').length }));
    console.log('     size: ' + sz.sum + '\n     cost: ' + sz.cost);
    ok('Size and handling gives the build\'s size in one line', /\d.* m long × .* m wide × .* m tall/.test(sz.sum));
    ok('Frame cost names the heaviest parts', sz.costRows > 0 && /Heaviest|triangles/.test(sz.cost));
    await p.locator('.sw-health').screenshot({ path: path.join(SP, 'build-check-open.png') });
    const pick = await p.evaluate(() => { const b = document.querySelector('.sw-size [data-bc="stretch"], .sw-cost [data-bcs]'); if (!b) return null; b.click(); return true; });
    if (pick) { await p.waitForTimeout(400); const r = await p.evaluate(() => ({ only: document.querySelector('#swOnlyIdx').checked, shown: document.querySelectorAll('#swRows .sw-row').length, sel: document.querySelectorAll('#swRows .sw-row.sel').length })); ok('Show lists only the picked parts, selected', r.only && r.shown > 0 && r.sel === r.shown); await p.click('#swOnlyIdx'); await p.waitForTimeout(200); }
    // a part far out on its own is named as stretching the ship (the save isn't written)
    await p.evaluate(() => { const base = shipBuild(S.wright.slot), objs = g(base, 'Objects'), c = cloneJSON(objs[objs.length - 1]), pos = g(c, 'Position'); set(c, 'Position', [N(String(num(pos[0]) + 60)), pos[1], pos[2]]); objs.push(c); render(); });
    await p.waitForFunction(() => /stretch/.test(document.querySelector('.sw-size .bc-sum').textContent), null, { timeout: 30000 });
    const st = await p.evaluate(() => ({ sum: document.querySelector('.sw-size .bc-sum').textContent, rows: [...document.querySelectorAll('.sw-size .bc-list li')].map((l) => l.innerText.replace(/\s+/g, ' ')) }));
    console.log('     ' + st.sum + ' / ' + st.rows.join(' / '));
    ok('a part far out on its own is named as stretching the ship', /1 part stretches it/.test(st.sum) && st.rows.length >= 1 && /\d m longer/.test(st.rows[0]));
    await p.locator('.sw-size').screenshot({ path: path.join(SP, 'build-check-size.png') });
    await p.locator('.sw-cost').screenshot({ path: path.join(SP, 'build-check-cost.png') });
    await p.evaluate(() => { const objs = g(shipBuild(S.wright.slot), 'Objects'); objs.pop(); render(); });
    await p.waitForSelector('.sw-sound .sw-sndchip', { timeout: 20000 });
    // folded, it's one line each
    await p.evaluate(() => document.querySelectorAll('.sw-health details.bc-sec').forEach((d) => { d.open = false; }));
    await p.locator('.sw-health').screenshot({ path: path.join(SP, 'build-check-folded.png') });
    await p.evaluate(() => document.querySelectorAll('.sw-health details.bc-sec').forEach((d) => { d.open = true; }));
    await p.click('[data-a="showsnd"]'); await p.waitForTimeout(400);
    const rows = await p.evaluate(() => ({ shown: document.querySelectorAll('#swRows .sw-row').length, marked: document.querySelectorAll('#swRows .sw-row .sw-snd').length, sel: document.querySelectorAll('#swRows .sw-row.sel').length, only: document.querySelector('#swOnlySnd').checked }));
    console.log('     ' + JSON.stringify(rows));
    ok('Show them lists only the sound parts, marked and selected', rows.only && rows.shown > 0 && rows.shown === rows.marked && rows.sel === rows.shown);
    await p.click('#swOnlySnd'); await p.waitForTimeout(200);
    ok('unticking shows the whole build again', await p.evaluate(() => document.querySelectorAll('#swRows .sw-row').length) > rows.shown);
    await p.locator('details.sw-parts').screenshot({ path: path.join(SP, 'sw-sounds-parts.png') });
    // loudness and the quiet parts mod (owner 2026-12-17), on a corvette with the space station's crystal (STA_22)
    // this save may have no Condensed Stellar Ice: put one on the corvette in view (the save isn't written)
    await p.evaluate((i) => { const base = (g(ps(), 'PersistentPlayerBases') || []).find((b) => str(g(b, 'BaseType', 'PersistentBaseTypes')) === 'PlayerShipBase' && num(g(b, 'UserData')) === i); const objs = g(base, 'Objects'); if (!objs.some((o) => /STA_22/.test(str(g(o, 'ObjectID'))))) { const c = cloneJSON(objs[objs.length - 1]); set(c, 'ObjectID', '^STA_22'); objs.push(c); } }, best.i);
    const withIce = await p.evaluate(() => [...document.querySelectorAll('.sw-corv')].map((x) => +x.dataset.i).find((i) => (g((g(ps(), 'PersistentPlayerBases') || []).find((b) => str(g(b, 'BaseType', 'PersistentBaseTypes')) === 'PlayerShipBase' && num(g(b, 'UserData')) === i) || {}, 'Objects') || []).some((o) => /STA_22/.test(str(g(o, 'ObjectID'))))));
    if (withIce != null) {
      await p.evaluate((i) => { S.wright.slot = i; render(); }, withIce);
      await p.waitForFunction(() => document.querySelectorAll('.sw-sndchip').length > 0, null, { timeout: 20000 });
      const first = await p.evaluate(() => document.querySelector('.sw-sndrow .sw-sndchip').innerText);
      ok('the crystal is marked Loud and listed first', /LOUD/i.test(first) && /STA_22|Stellar/i.test(first));
      ok('a note offers to quiet loud parts', await p.isVisible('.sw-quietnote'));
      await p.click('.sw-sndbtns [data-a="quietmod"]'); await p.waitForSelector('.qm-row');
      await p.evaluate(() => { const sel = [...document.querySelectorAll('.qm-row')].find((r) => /STA_22|Stellar/.test(r.innerText)).querySelector('select'); sel.value = 'near'; });
      await p.click('#dlgActs .btn.primary'); await p.waitForTimeout(800);
      const mod = path.join(game, 'MODS', 'HarmoniousDryDock_QuietParts');
      const man = fs.existsSync(path.join(mod, 'quietparts.json')) && JSON.parse(fs.readFileSync(path.join(mod, 'quietparts.json'), 'utf8'));
      ok('Save the mod writes the mod folder with the crystal kept close', man && man.parts.STA_22 === 'near' && fs.existsSync(path.join(mod, 'MODELS/SPACE/POI/CRYSTAL/ENTITIES/CRYSTALDATA.ENTITY.MBIN')));
      await p.waitForSelector('.sw-quietnote'); ok('Build check says the mod is on and the chip says quiet', /Silent Meditation is on/.test(await p.innerText('.sw-quietnote')) && /quiet/.test(await p.evaluate(() => document.querySelector('.sw-sndrow .sw-sndchip').innerText)));
      await p.screenshot({ path: path.join(SP, 'sw-quiet.png') });
      // the Mods page lists the same parts and can take the mod away and put it back (owner 2026-12-20)
      await p.click('.sw-quietnote [data-a="modspage"]'); await p.waitForSelector('#modQuiet .mod-parts li');
      ok('the Mods page lists the quietened part', /Condensed Stellar Ice|STA_22/.test(await p.innerText('#modQuiet')) && /^on$/i.test(await p.textContent('#modQuiet .mod-pill')));
      await p.screenshot({ path: path.join(SP, 'mods-quiet.png') });
      await p.click('[data-md="alloff"]'); await p.click('#dlgActs .btn.danger'); await p.waitForSelector('[data-md="allback"]');
      ok('Turn off all removes the quiet parts mod', !fs.existsSync(mod));
      await p.click('[data-md="allback"]'); await p.waitForSelector('[data-md="alloff"]');
      ok('Turn them back on puts it back', fs.existsSync(path.join(mod, 'quietparts.json')));
      await p.click('[data-s="shipwright"]'); await p.waitForSelector('.sw-quietnote');
      await p.click('.sw-quietnote [data-a="quietmod"]'); await p.waitForSelector('.qm-row');
      await p.locator('#dlgBody').screenshot({ path: path.join(SP, 'sw-quiet-dialog.png') });
      await p.click('#qmCopy'); await p.waitForTimeout(400);
      const code = await p.inputValue('#qmCode');
      ok('Copy a code makes a quiet settings code', /^HDQ1:[A-Za-z0-9+/]+$/.test(code));
      await p.click('#dlgActs .btn.danger'); await p.waitForTimeout(800);
      ok('Remove the mod takes the folder away', !fs.existsSync(mod));
      // a crewmate pastes the code: the dialog comes back with the crystal set, and saving makes the same mod
      await p.click('.sw-sndbtns [data-a="quietmod"]'); await p.waitForSelector('.qm-row');
      await p.fill('#qmCode', 'here you go ```' + code + '```'); await p.click('#qmUse'); await p.waitForSelector('.qm-from');
      const sel = await p.evaluate(() => [...document.querySelectorAll('.qm-row')].find((r) => /STA_22|Stellar/.test(r.innerText)).querySelector('select').value);
      ok('Use it puts the code\'s settings in the dialog', sel === 'near');
      await p.click('#dlgActs .btn.primary'); await p.waitForTimeout(800);
      const man2 = fs.existsSync(path.join(mod, 'quietparts.json')) && JSON.parse(fs.readFileSync(path.join(mod, 'quietparts.json'), 'utf8'));
      ok('…and Save the mod makes the same mod', man2 && man2.parts.STA_22 === 'near');
      ok('a damaged code is refused', await p.evaluate(async () => { try { await quietCodeRead('HDQ1:AAAAAAAAAAAA'); return false; } catch (e) { return /damaged|no parts/.test(e.message); } }));
    } else console.log('     (no corvette with STA_22 in this save; mod steps skipped)');
    ok('no page errors', !errs.length); if (errs.length) console.log(errs);
  } finally { await b.close(); proc.kill(); }
  console.log(fails.length ? `\n${fails.length} FAILED` : '\nALL PASS'); process.exit(fails.length ? 1 : 0);
})();
