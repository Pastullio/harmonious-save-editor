const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const { spawn } = require('child_process');
// Emotes (owner 2026-12-22): the Mods page's Emotes card, the picker playing animations on the traveller, and the mod.
// Usage: node test/e2e/test_emotes.js <folder with a save pair> <PCBANKS with the player model and emote files> <scratch>
// (the owner's files packed into test archives; never committed)
const [FX, BANKS, SP] = process.argv.slice(2); const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
(async () => {
  const S2 = path.resolve(SP), cfg = path.join(S2, 'emcfg'), root = path.join(S2, 'emroot'), home = path.join(S2, 'emhome');
  for (const d of [cfg, root, home]) fs.rmSync(d, { recursive: true, force: true });
  const mods = path.join(path.dirname(path.resolve(BANKS)), 'MODS'); fs.rmSync(mods, { recursive: true, force: true });
  fs.mkdirSync(path.join(root, 'st_1'), { recursive: true }); fs.mkdirSync(path.join(home, 'Documents'), { recursive: true });
  for (const f of fs.readdirSync(FX).filter((x) => x.endsWith('.hg'))) fs.copyFileSync(path.join(FX, f), path.join(root, 'st_1', f));
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', root, '-port', '48093'], { env: { ...process.env, HOME: home, XDG_CONFIG_HOME: cfg, HSE_BLENDER: '/nonexistent', HSE_GAME: path.resolve(BANKS) } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch({ args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] }); const p = await b.newPage({ viewport: { width: +(process.env.VW || 1500), height: 1000 } });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  try {
    await p.addInitScript(() => { localStorage.setItem('hse-find-asked', '1'); localStorage.setItem('hse-folds', JSON.stringify({ 'emo-gestures': true })); });
    await p.goto(url); await p.waitForSelector('.slot-row'); await p.click('.slot-row'); await p.waitForSelector('#app:not(.hidden)');
    await p.evaluate(() => go('mods'));
    await p.waitForSelector('[data-mod="emo"]'); await p.click('[data-mod="emo"]');
    await p.waitForSelector('#modEmotes #emoList li[data-a]', { timeout: 120000 });
    const card = await p.textContent('#modEmotes');
    console.log('     ' + card.replace(/\s+/g, ' ').slice(0, 220));
    ok('the card counts the animations', /537 animations on your traveller, 32 of them/.test(card));
    // the skinning: at rest it gives the same model as the baked one
    const rest = await p.evaluate(async () => {
      const m = await emoteModel(); if (!m) return null;
      const before = m.prims.filter((x) => x.skin).map((x) => Float32Array.from(x.pos)); GLTEX.pose(m, new Map());
      let d = 0; m.prims.filter((x) => x.skin).forEach((x, k) => { for (let i = 0; i < x.pos.length; i++) d = Math.max(d, Math.abs(x.pos[i] - before[k][i])); });
      const clip = await emoteClip('0H_IDLE'); GLTEX.pose(m, clipLocals(clip, 0));
      let lo = Infinity, hi = -Infinity; m.prims.forEach((x) => { for (let i = 1; i < x.pos.length; i += 3) { lo = Math.min(lo, x.pos[i]); hi = Math.max(hi, x.pos[i]); } });
      return { skinned: m.prims.filter((x) => x.skin).length, prims: m.prims.length, d, height: hi - lo, nodes: clip.nodes.length, frames: clip.frames };
    });
    console.log('     ' + JSON.stringify(rest));
    ok('the traveller is skinned', rest && rest.skinned > 0);
    ok('skinning at rest matches the model', rest && rest.d < 0.002);
    ok('the idle stands the traveller up at its height', rest && rest.height > 1.5 && rest.height < 2.4);
    ok('the ones under a second are hidden', (await p.$$('#emoList li[data-a]')).length === 468);
    await p.click('.emo-filt > summary'); await p.check('#emoShort'); ok('the filters box says how many are on', /1 on/.test(await p.textContent('#emoFiltOn'))); await p.waitForTimeout(100);
    ok('and come back when asked', (await p.$$('#emoList li[data-a]')).length === 537);
    await p.uncheck('#emoShort');
    await p.fill('#emoQ', 'sit happy'); await p.waitForTimeout(200);
    const sit = await p.$$eval('#emoList li[data-a]', (l) => l.map((x) => x.dataset.a));
    console.log('     search: ' + sit.join(' '));
    ok('search finds by words', sit.includes('0H_SIT_HAPPY_01'));
    await p.click('#emoList li[data-a="0H_SIT_HAPPY_01"]');
    await p.waitForFunction(() => /Sit happy 1 · /.test(document.querySelector('#emoNow').textContent), null, { timeout: 60000 });
    await p.waitForTimeout(1500);
    const lit = await p.evaluate(() => { const c = document.querySelector('#emoCv'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n++; return n; });
    ok('the traveller is drawn', lit > 5000);
    await p.locator('#modsWrap').screenshot({ path: path.join(SP, 'emotes-sit.png') });
    const a1 = await p.evaluate(() => document.querySelector('#emoCv').toDataURL()); await p.waitForTimeout(700);
    const a2 = await p.evaluate(() => document.querySelector('#emoCv').toDataURL());
    ok('it moves', a1 !== a2);
    // pick three: one by its tick box, one with the button, one renamed and set to keep going
    await p.click('#emoAdd');
    await p.fill('#emoQ', 'angry'); await p.waitForTimeout(150);
    const angry = await p.$$eval('#emoList li[data-a]', (l) => l.map((x) => x.dataset.a)); console.log('     angry: ' + angry.slice(0, 6).join(' '));
    await p.check(`#emoList [data-pick="${angry[0]}"]`);
    await p.fill('#emoQ', 'chatter'); await p.waitForTimeout(150);
    const chat = await p.$$eval('#emoList li[data-a]', (l) => l.map((x) => x.dataset.a));
    await p.click(`#emoList li[data-a="${chat[0]}"]`); await p.waitForTimeout(800); await p.click('#emoAdd');
    await p.fill('[data-title="2"]', 'Chit chat');
    await p.click('[data-up="2"]');
    const pk = await p.evaluate(() => JSON.parse(localStorage.getItem('hse-emote-picks')));
    console.log('     picks: ' + JSON.stringify(pk));
    ok('picks kept in order with names and loops', pk.length === 3 && pk[0].anim === '0H_SIT_HAPPY_01' && pk[0].loop === true && pk[1].title === 'Chit chat');
    ok('the gesture tiles show their pose icons', await p.waitForFunction(() => [...document.querySelectorAll('#emoPicks img')].filter((i) => i.src.startsWith('data:image/png')).length === 3, null, { timeout: 60000 }).then(() => true, () => false));
    ok('unsaved changes are pointed out', await p.isVisible('#emoDirty'));
    await p.locator('#modsWrap').screenshot({ path: path.join(SP, 'emotes-picks.png') });
    // make it
    const msgs = []; await p.exposeFunction('noteToast', (m) => msgs.push(m)); await p.evaluate(() => { const t = window.toast; window.toast = (m, e) => { noteToast(String(m)); return t(m, e); }; });
    await p.click('[data-md="emosave"]');
    await p.waitForFunction(() => document.querySelector('#modEmotes .mod-pill.on'), null, { timeout: 120000 });
    console.log('     ' + msgs.join(' / '));
    const dir = path.join(mods, 'HarmoniousDryDock_Emotes');
    const files = fs.existsSync(dir) ? fs.readdirSync(dir, { recursive: true }).map(String).sort() : [];
    console.log('     ' + files.join(', '));
    ok('the mod has the list, the names and three icons', files.includes(path.join('METADATA', 'UI', 'EMOTEMENU.MBIN')) && files.includes('LocTable.MXML') && files.filter((f) => f.endsWith('.DDS')).length === 3);
    const menu = fs.readFileSync(path.join(dir, 'METADATA', 'UI', 'EMOTEMENU.MBIN'));
    ok('the list has the game\'s 32 and three more', menu.readUInt32LE(0x28) === 35);
    const loc = fs.readFileSync(path.join(dir, 'LocTable.MXML'), 'utf8');
    ok('the names are in the LocTable', /value="Chit chat"/.test(loc) && /value="Sit happy 1"/.test(loc));
    const dds = fs.readFileSync(path.join(dir, files.find((f) => f.endsWith('.DDS'))));
    let opaque = 0; for (let i = 128 + 3; i < dds.length; i += 4) if (dds[i] > 0) opaque++;
    ok('an icon shows the traveller', dds.slice(0, 4).toString() === 'DDS ' && dds.length === 128 + 128 * 128 * 4 && opaque > 1500);
    const card2 = await p.textContent('#modEmotes'); console.log('     ' + card2.replace(/\s+/g, ' ').slice(0, 220));
    ok('the list says how many and the pane keeps them', /Way of Motion\s*3 gestures/.test(await p.innerText('[data-mod="emo"]')) && await p.$eval('[data-title="1"]', (x) => x.value) === 'Chit chat' && !(await p.isVisible('#emoDirty')));
    await p.locator('#modsWrap').screenshot({ path: path.join(SP, 'emotes-card.png') });
    // remove
    await p.click('#modEmotes [data-md="emooff"]'); await p.click('#dlgActs .btn.danger');
    await p.waitForFunction(() => !document.querySelector('#modEmotes .mod-pill.on'), null, { timeout: 30000 });
    ok('Remove takes the folder away', !fs.existsSync(dir));
    ok('no page errors', errs.length === 0); if (errs.length) console.log(errs.join('\n'));
  } catch (e) { console.log(e); fails.push('crash'); }
  await b.close(); proc.kill();
  console.log(fails.length ? 'FAILED: ' + fails.join(', ') : 'ALL PASS'); process.exit(fails.length ? 1 : 0);
})();
