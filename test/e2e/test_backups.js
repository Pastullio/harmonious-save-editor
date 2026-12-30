const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const { spawn } = require('child_process');
const C = require('../../src/codec.js');
// Backups window (owner 2026-12-29): list the slot's backups, open one to look, put one back.
// Usage: node test/e2e/test_backups.js <fixture dir with save3.hg pair> <scratch dir> [screenshot dir]
const FX = process.argv[2], SP = process.argv[3]; const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
const read = (dir, f) => C.readSave(new Uint8Array(fs.readFileSync(path.join(dir, f))), new Uint8Array(fs.readFileSync(path.join(dir, 'mf_' + f))), f);
const shipName = (dir, f) => { const m = C.stringifyJSON(read(dir, f).json).match(/"(First|Second|Third)"/); return m ? m[1] : null; };
(async () => {
  const cfg = path.join(SP, 'bkcfg'), root = path.join(SP, 'bkroot'), home = path.join(SP, 'bkhome'), acct = path.join(root, 'st_76561198000000000');
  for (const d of [cfg, root, home]) fs.rmSync(d, { recursive: true, force: true });
  fs.mkdirSync(acct, { recursive: true }); fs.mkdirSync(home, { recursive: true });
  for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync(path.join(FX, f), path.join(acct, f));
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', root, '-port', '48073'], { env: { ...process.env, HOME: home, XDG_CONFIG_HOME: cfg, HSE_BLENDER: '/nonexistent', HSE_GAME: '/nonexistent' } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch();
  try {
    const q = await (await b.newContext()).newPage(); const errs = []; q.on('pageerror', (e) => errs.push(e.message));
    await q.goto(url); await q.waitForSelector('.slot-row'); await q.click('.slot-row'); await q.waitForSelector('#app:not(.hidden)');
    await q.waitForFunction(() => S.src && S.src.seen);
    const saveAs = async (nm) => {
      await q.evaluate((nm) => { const s = g(ps(), 'ShipOwnership')[0]; set(s, 'Name', nm); markDirty(); }, nm);
      await q.click('#saveBtn'); await q.waitForSelector('#dlg[open]'); await q.click('#dlgActs .btn.primary');
      await q.waitForFunction(() => !S.dirty); await q.waitForTimeout(1200);   // backups are stamped to the second
    };
    await q.click('#backupsBtn'); await q.waitForSelector('#dlg[open]');
    ok('no backups yet says so', /No backups of this save yet/.test(await q.textContent('#dlgBody')));
    await q.click('#dlgX'); await q.waitForFunction(() => !$('#dlg').open);
    await saveAs('First'); await saveAs('Second');
    ok('the game has the second', shipName(acct, 'save3.hg') === 'Second');
    await q.click('#backupsBtn'); await q.waitForSelector('.bk-row');
    if (process.argv[4]) await q.screenshot({ path: path.join(process.argv[4], 'backups.png') });
    const rows = await q.$$eval('.bk-row', (r) => r.map((x) => x.textContent));
    console.log('     ' + rows.length + ' rows: ' + rows.map((r) => r.replace(/\s+/g, ' ').slice(0, 90)).join(' | '));
    ok('two backups listed (one per write)', rows.length === 2);
    ok('the newest is marked', await q.$eval('.bk-row', (r) => r.classList.contains('newest')));
    ok('rows name play time from the meta', rows.every((r) => /played/.test(r)));
    // open the newest backup: the save as it was before the second write = First
    await q.click('[data-bko="0"]'); await q.waitForFunction(() => S.fromBackup);
    ok('the backup is open and marked unsaved', await q.evaluate(() => S.dirty && /Backup/.test($('#status').textContent)));
    ok('it holds the first edit', await q.evaluate(() => str(g(g(ps(), 'ShipOwnership')[0], 'Name'))) === 'First');
    ok('a banner says it is a backup', await q.isVisible('.bk-banner'));
    if (process.argv[4]) await q.screenshot({ path: path.join(process.argv[4], 'backup-open.png') });
    ok('nothing written yet', shipName(acct, 'save3.hg') === 'Second');
    ok('the meta will be written for save3', await q.evaluate(() => S.save.meta.slot === C.slotFromName('save3.hg')));
    // go back to the game's save
    await q.click('[data-bkback]'); await q.waitForSelector('#dlg[open]'); await q.click('#dlgActs .btn.primary');
    await q.waitForFunction(() => !S.fromBackup && !S.dirty);
    ok('back to the save in the game', await q.evaluate(() => str(g(g(ps(), 'ShipOwnership')[0], 'Name'))) === 'Second');
    // put the oldest one back in one go
    await q.click('#backupsBtn'); await q.waitForSelector('.bk-row');
    await q.click('[data-bkp="1"]'); await q.waitForSelector('#dlg[open] #dlgActs .btn.primary'); await q.click('#dlgActs .btn.primary');
    await q.waitForFunction(() => !S.dirty && !S.fromBackup); await q.waitForTimeout(300);
    ok('the original is back in the game', shipName(acct, 'save3.hg') === null && C.stringifyJSON(read(acct, 'save3.hg').json) === C.stringifyJSON(read(FX, 'save3.hg').json));
    ok('the meta still decrypts as save3', read(acct, 'save3.hg').meta.slot === C.slotFromName('save3.hg'));
    await q.click('#backupsBtn'); await q.waitForSelector('.bk-row');
    ok('putting it back made a backup of what was there', (await q.$$('.bk-row')).length === 3);
    ok('no page errors', errs.length === 0); if (errs.length) console.log(errs);
  } catch (e) { fails.push(String(e)); console.log(e); }
  await b.close(); proc.kill();
  console.log(fails.length ? 'FAILED: ' + fails.length : 'ALL PASS'); process.exit(fails.length ? 1 : 0);
})();
