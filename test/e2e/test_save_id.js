// A save's identity (owner 2026-12-09): copies made with Copy to a new slot kept the original's SaveUniversalId (in
// CommonStateData and in the meta file's words 87-88), so with cross-save on the game's load menu showed SAVE CONFLICT
// for the original and every copy. A copy now gets an identity of its own, and the save list flags slots that share
// one (copies made before) with Make it a separate save, which gives the copy a new one and leaves the original alone.
// Usage: node test/e2e/test_save_id.js <fixture dir from make_fixture.py> <scratch dir>   (needs dist/hse-linux)
const { chromium } = require('/opt/npm-tools/node_modules/playwright');
const { spawn } = require('child_process'); const fs = require('fs'); const path = require('path');
const C = require(path.join(__dirname, '../../src/codec.js'));
const [FX, SP] = process.argv.slice(2);
const ID = '0x1122334455667788';
const ACC = SP + '/saveid/NMS/st_76561190000000001';
fs.rmSync(SP + '/saveid', { recursive: true, force: true }); fs.mkdirSync(ACC, { recursive: true });
const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };

// the fixture as a real save would be: the identity in the data too, written as slot 1 (save.hg)
function writePair(name, save) {
  save.meta.slot = C.slotFromName(name);
  const out = C.writeSave(save, { timestamp: save.meta.info.timestamp });
  fs.writeFileSync(ACC + '/' + name, out.data); fs.writeFileSync(ACC + '/mf_' + name, out.meta);
}
const read = (name) => C.readSave(fs.readFileSync(ACC + '/' + name), fs.readFileSync(ACC + '/mf_' + name), name);
const idOf = (s) => ({ data: s.json.get('<h0').get('WmU'), meta: s.meta.info.saveId });
const base = C.readSave(fs.readFileSync(FX + '/save3.hg'), fs.readFileSync(FX + '/mf_save3.hg'), 'save3.hg');
base.json.get('<h0').set('WmU', ID);
writePair('save.hg', base);
ok('the codec reads the identity from the meta file', read('save.hg').meta.info.saveId === ID);

(async () => {
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', SP + '/saveid/NMS', '-port', '47967'],
    { env: { ...process.env, XDG_CONFIG_HOME: SP + '/saveid/cfg', HOME: SP + '/saveid/home' } });
  fs.mkdirSync(SP + '/saveid/home/Documents', { recursive: true });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1280, height: 900 } });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  try {
    await p.goto(url); await p.waitForSelector('.slot-row');
    ok('one save, no warning', (await p.$$('.slot-twin')).length === 0);

    // a copy made now has an identity of its own, in the data and the meta alike
    await p.click('[data-copy]'); await p.waitForSelector('#copyName');
    await p.click('#dlgActs .btn.primary');
    await p.waitForFunction(() => document.querySelectorAll('.slot-card').length === 2, null, { timeout: 15000 });
    const cp = idOf(read('save3.hg'));
    ok('the copy has a new identity (' + cp.data + ')', /^0x[0-9A-F]{16}$/.test(cp.data) && cp.data !== ID);
    ok('…the same in its meta file', cp.meta === cp.data);
    ok('…and the original keeps its own', idOf(read('save.hg')).data === ID && idOf(read('save.hg')).meta === ID);
    ok('no warning: they are separate saves', (await p.$$('.slot-twin')).length === 0);

    // a copy made by an earlier DryDock: the same files in slot 3 (save5.hg)
    writePair('save5.hg', C.readSave(fs.readFileSync(ACC + '/save.hg'), fs.readFileSync(ACC + '/mf_save.hg'), 'save.hg'));
    await p.evaluate(() => appListAccount(S.appAcct));
    await p.waitForFunction(() => document.querySelectorAll('.slot-twin').length === 2, null, { timeout: 15000 });
    const notes = await p.$$eval('.slot-twin', (n) => n.map((x) => ({ text: x.innerText, btn: !!x.querySelector('[data-own]') })));
    console.log(notes.map((n) => n.text).join('\n'));
    ok('both slots say they are the same save', notes.length === 2 && notes.every((n) => /Same save as slot/.test(n.text)));
    ok('only the copy (the later slot) offers Make it a separate save', notes.filter((n) => n.btn).length === 1 && (await p.getAttribute('[data-own]', 'data-own')) === '3');

    const before = fs.readFileSync(ACC + '/save.hg');
    await p.click('[data-own]'); await p.waitForSelector('#dlgActs .btn.primary');
    await p.click('#dlgActs .btn.primary');
    await p.waitForFunction(() => document.querySelectorAll('.slot-twin').length === 0, null, { timeout: 15000 });
    const fixed = read('save5.hg'), fid = idOf(fixed);
    ok('the copy has its own identity now (' + fid.data + ')', fid.data !== ID && fid.meta === fid.data);
    ok('…and nothing else in it changed', fixed.meta.info.saveName === base.meta.info.saveName && fixed.meta.info.timestamp === base.meta.info.timestamp
      && C.stringifyJSON(fixed.json).replace(fid.data, ID) === C.stringifyJSON(read('save.hg').json));
    ok('the original was not touched', Buffer.compare(before, fs.readFileSync(ACC + '/save.hg')) === 0);
    const bk = SP + '/saveid/home/Documents/Harmonious Save Editor';
    const backups = (function walk(d) { try { return fs.readdirSync(d, { withFileTypes: true }).flatMap((e) => e.isDirectory() ? walk(d + '/' + e.name) : [d + '/' + e.name]); } catch { return []; } })(SP + '/saveid');
    ok('the copy was backed up before it was rewritten', backups.some((f) => /backups?\//i.test(f) && /save5\.hg$/.test(f)));
    ok('no page errors', errs.length === 0);
    if (errs.length) console.log(errs);
  } finally { await b.close(); proc.kill(); }
  console.log(fails.length ? 'FAILED: ' + fails.length : 'ALL PASS');
  process.exit(fails.length ? 1 : 0);
})();
