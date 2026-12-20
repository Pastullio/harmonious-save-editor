// LiveLink update notice (owner 2026-12-20): when this DryDock carries a newer LiveLink add-on than the one Blender last
// reported, it says so once (localStorage hse-addon-seen / hse-addon-told) and offers to get it.
// Usage: node test/e2e/test_addon_notice.js <fixture dir from make_fixture.py> <scratch dir>   (needs dist/hse-linux)
const { chromium } = require('/opt/npm-tools/node_modules/playwright');
const { spawn } = require('child_process'); const fs = require('fs'); const path = require('path');
const [FX, SP] = process.argv.slice(2);
const R = SP + '/addonnote', ACC = R + '/NMS/st_76561190000000001';
fs.rmSync(R, { recursive: true, force: true }); fs.mkdirSync(ACC, { recursive: true }); fs.mkdirSync(R + '/home/Documents', { recursive: true });
for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync(FX + '/' + f, ACC + '/' + f);
const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
(async () => {
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', R + '/NMS', '-port', '47968'],
    { env: { ...process.env, XDG_CONFIG_HOME: R + '/cfg', HOME: R + '/home' } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch(); const p = await b.newPage();
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  try {
    await p.goto(url); await p.waitForSelector('.slot-row');
    const latest = await p.evaluate(async () => (await (await api('/api/live/status')).json()).addonLatest);
    ok('DryDock knows its own add-on version (' + latest + ')', /^\d+\.\d+\.\d+$/.test(latest));
    // someone who never used LiveLink hears nothing
    await p.evaluate(() => { localStorage.setItem('hse-seen-version', 'x'); addonCheck(); });
    await p.waitForTimeout(1500);
    ok('no notice without LiveLink', !(await p.$('dialog[open]')));
    // Blender last reported an older add-on
    await p.evaluate(() => { localStorage.setItem('hse-addon-seen', '1.0.0'); ADDON.told = false; addonCheck(); });
    await p.waitForSelector('dialog[open]', { timeout: 5000 });
    const text = await p.$eval('dialog[open]', (d) => d.innerText);
    ok('the notice names both versions', text.includes('LiveLink has an update') && text.includes(latest) && text.includes('1.0.0'));
    await p.click('dialog[open] .btn.ghost');
    await p.evaluate(() => { ADDON.told = false; addonCheck(); }); await p.waitForTimeout(1500);
    ok('told once per new version', !(await p.$('dialog[open]')));
    await p.evaluate(() => { localStorage.setItem('hse-addon-seen', ''); localStorage.removeItem('hse-addon-told'); localStorage.setItem('hse-addon-seen', '99.0.0'); ADDON.told = false; addonCheck(); });
    await p.waitForTimeout(1500);
    ok('no notice when the add-on is up to date', !(await p.$('dialog[open]')));
    ok('no page errors', errs.length === 0); if (errs.length) console.log(errs);
  } catch (e) { console.log(e); fails.push('crash'); }
  await b.close(); proc.kill();
  console.log(fails.length ? 'FAILED: ' + fails.join(', ') : 'ALL PASS'); process.exit(fails.length ? 1 : 0);
})();
