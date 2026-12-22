const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const { spawn } = require('child_process');
const C = require('../../src/codec.js');
// A save slot is two files (restore point and autosave) and the game can load either (owner 2026-12-22: Optimise was
// written to save2.hg and the game came back with the other file's older modules). Save to game writes both.
// Usage: node test/e2e/test_save_twin.js <fixture dir with save3.hg pair> <scratch dir>
const FX = process.argv[2], SP = process.argv[3]; const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
const read = (dir, f) => C.readSave(new Uint8Array(fs.readFileSync(path.join(dir, f))), new Uint8Array(fs.readFileSync(path.join(dir, 'mf_' + f))), f);
(async () => {
  const cfg = path.join(SP, 'twincfg'), root = path.join(SP, 'twinroot'), home = path.join(SP, 'twinhome'), acct = path.join(root, 'st_76561198000000000');
  for (const d of [cfg, root, home]) fs.rmSync(d, { recursive: true, force: true });
  fs.mkdirSync(acct, { recursive: true }); fs.mkdirSync(home, { recursive: true });
  for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync(path.join(FX, f), path.join(acct, f));
  // the slot's other file: the same save an hour older, with its own meta key
  const s3 = read(acct, 'save3.hg'), o4 = C.writeSave({ ...s3, meta: { ...s3.meta, slot: C.slotFromName('save4.hg') } }, { timestamp: (s3.meta.info.timestamp || Math.floor(Date.now() / 1000)) - 3600 });
  fs.writeFileSync(path.join(acct, 'save4.hg'), o4.data); fs.writeFileSync(path.join(acct, 'mf_save4.hg'), o4.meta);
  const old = new Date(Date.now() - 3600e3); for (const f of ['save4.hg', 'mf_save4.hg']) fs.utimesSync(path.join(acct, f), old, old);
  ok('the made-up autosave reads with its own key', read(acct, 'save4.hg').meta.slot === C.slotFromName('save4.hg'));
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', root, '-port', '48071'], { env: { ...process.env, HOME: home, XDG_CONFIG_HOME: cfg, HSE_BLENDER: '/nonexistent', HSE_GAME: '/nonexistent' } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch();
  try {
    const q = await (await b.newContext()).newPage(); const errs = []; q.on('pageerror', (e) => errs.push(e.message));
    await q.goto(url); await q.waitForSelector('.slot-row'); await q.click('.slot-row'); await q.waitForSelector('#app:not(.hidden)');
    await q.waitForFunction(() => S.src && S.src.seen);
    ok('the newer file is the one open', await q.evaluate(() => S.src.dataName) === 'save3.hg');
    ok('its twin is save4.hg', await q.evaluate(() => slotTwin('save3.hg') === 'save4.hg' && slotTwin('save4.hg') === 'save3.hg' && slotTwin('save.hg') === 'save2.hg' && slotTwin('save2.hg') === 'save.hg' && slotTwin('accountdata.hg') === null));
    await q.evaluate(() => { const s = g(ps(), 'ShipOwnership')[0]; set(s, 'Name', 'Twin test'); markDirty(); });
    await q.evaluate(() => { window.__toasts = []; const t = toast; toast = (m, ...a) => { window.__toasts.push(m); return t(m, ...a); }; });
    await q.click('#saveBtn'); await q.waitForSelector('#dlg[open]'); await q.click('#dlgActs .btn.primary');
    await q.waitForFunction(() => !S.dirty); await q.waitForTimeout(300);
    const toast = await q.evaluate(() => window.__toasts.join(' | '));
    console.log('     ' + toast);
    const nm = (f) => { const j = read(acct, f).json; return C.stringifyJSON(j).includes('"Twin test"'); };
    ok('the change is in the open file', nm('save3.hg'));
    ok('…and in the other file of the slot', nm('save4.hg'));
    ok('both metas decrypt with their own slot', read(acct, 'save3.hg').meta.slot === C.slotFromName('save3.hg') && read(acct, 'save4.hg').meta.slot === C.slotFromName('save4.hg'));
    ok('both files are the same save', C.stringifyJSON(read(acct, 'save3.hg').json) === C.stringifyJSON(read(acct, 'save4.hg').json));
    const bk = path.join(cfg, 'HarmoniousSaveEditor', 'backups', 'st_76561198000000000'), dirs = fs.existsSync(bk) ? fs.readdirSync(bk) : [];
    ok('both were backed up first', dirs.some((d) => d.endsWith('_save3')) && dirs.some((d) => d.endsWith('_save4')));
    ok('the toast names both', /save3\.hg and save4\.hg|save4\.hg and save3\.hg/.test(toast));
    ok('nothing looks stale after our own write', (await q.evaluate(() => diskStale())) === null);
    ok('no page errors', errs.length === 0); if (errs.length) console.log(errs);
  } catch (e) { fails.push(String(e)); console.log(e); }
  await b.close(); proc.kill();
  console.log(fails.length ? 'FAILED: ' + fails.length : 'ALL PASS'); process.exit(fails.length ? 1 : 0);
})();
