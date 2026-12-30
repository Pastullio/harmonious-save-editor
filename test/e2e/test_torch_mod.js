// Path of Light, the flashlight mod (owner 2026-12-29): the Mods page writes GAMEDATA/MODS/HarmoniousDryDock_Torch with this PC's own
// GCGAMEPLAYGLOBALS.GLOBAL.MBIN, changed as picked; Remove takes it away. The archive is a stand-in in libMBIN's layout.
// Usage: node test/e2e/test_torch_mod.js <fixture dir from make_fixture.py> <PCBANKS with gcgameplayglobals.global.mbin> <scratch>
const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const { spawn } = require('child_process');
const [FX, BANKS, SP] = process.argv.slice(2).map((p) => path.resolve(p));
const R = SP + '/torchmod', ACC = R + '/NMS/st_76561190000000001', game = R + '/game/GAMEDATA', mod = game + '/MODS/HarmoniousDryDock_Torch';
fs.rmSync(R, { recursive: true, force: true }); fs.mkdirSync(ACC, { recursive: true }); fs.mkdirSync(game + '/PCBANKS', { recursive: true }); fs.mkdirSync(R + '/home/Documents', { recursive: true });
for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync(FX + '/' + f, ACC + '/' + f);
for (const f of fs.readdirSync(BANKS)) fs.copyFileSync(path.join(BANKS, f), path.join(game, 'PCBANKS', f));
const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
const f32 = (b, p) => b.readFloatLE(0x20 + p);
const findFile = (d) => { for (const e of fs.readdirSync(d, { withFileTypes: true })) { const p = path.join(d, e.name); if (e.isDirectory()) { const r = findFile(p); if (r) return r; } else if (/GCGAMEPLAYGLOBALS/.test(e.name)) return p; } return null; };
(async () => {
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', R + '/NMS', '-port', '48083'],
    { env: { ...process.env, HOME: R + '/home', XDG_CONFIG_HOME: R + '/cfg', HSE_BLENDER: '/nonexistent', HSE_GAME: game + '/PCBANKS' } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1280, height: 900 } });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  try {
    await p.goto(url); await p.evaluate(() => localStorage.setItem('hse-mods-pick', 'torch'));
    await p.waitForSelector('.slot-row'); await p.click('.slot-row'); await p.waitForSelector('#app:not(.hidden)');
    await p.evaluate(() => go('mods')); await p.waitForSelector('#modTorch');
    ok('Path of Light is in the list', /Path of Light/.test(await p.textContent('[data-mod="torch"]')));
    ok('no Remove before there is a mod', !(await p.$('[data-md="torchoff"]')));
    await p.click('[data-tcol="#4cff7a"]');
    await p.fill('#tmBrightN', '200'); await p.dispatchEvent('#tmBrightN', 'change');
    await p.fill('#tmWidthN', '150'); await p.dispatchEvent('#tmWidthN', 'change');
    await p.check('#tmDay');
    if (process.argv[5]) await p.screenshot({ path: process.argv[5] });
    await p.click('[data-md="torchsave"]');
    for (let t = 0; t < 30 && !fs.existsSync(mod + '/torchmod.json'); t++) await p.waitForTimeout(200);
    const f = fs.existsSync(mod) && findFile(mod); ok('the mod folder holds the gameplay settings', !!f);
    if (f) {
      const g = fs.readFileSync(f);
      console.log('     colour', f32(g, 0xD20).toFixed(3), f32(g, 0xD24).toFixed(3), f32(g, 0xD28).toFixed(3), 'strength', f32(g, 0x1BC8), 'fov', f32(g, 0x1B90), 'day off', g[0x20 + 0x1CB8]);
      ok('green, at the game\'s brightness', f32(g, 0xD20) < 0.4 && Math.abs(f32(g, 0xD24) - 1) < 1e-3);
      ok('twice as bright everywhere', [0x1BC8, 0x1B84, 0x1BF8, 0x1C08].every((o) => Math.abs(f32(g, o) - 8) < 1e-3));
      ok('1.5 times as wide', [0x1B90, 0x1B80, 0x1BF4, 0x1C04].every((o) => Math.abs(f32(g, o) - 75) < 1e-3));
      ok('works in daylight', g[0x20 + 0x1CB8] === 0);
      ok('under its archive path in capitals', /GCDATA[\\/]GCGAMEPLAYGLOBALS\.GLOBAL\.MBIN$/.test(f));
    }
    await p.waitForSelector('[data-md="torchoff"]');
    ok('the list says it is on', /colour/.test(await p.textContent('[data-mod="torch"]')) && /200 %/.test(await p.textContent('[data-mod="torch"]')));
    await p.evaluate(() => go('overview')); await p.evaluate(() => go('mods')); await p.waitForSelector('#modTorch');
    ok('its choices come back', (await p.inputValue('#tmBright')) === '200' && (await p.isChecked('#tmDay')) && !!(await p.$('[data-tcol="#4cff7a"].on')));
    await p.click('[data-md="torchoff"]');
    for (let t = 0; t < 30 && fs.existsSync(mod); t++) await p.waitForTimeout(200);
    ok('Remove takes the folder away', !fs.existsSync(mod));
    ok('no page errors', !errs.length); if (errs.length) console.log(errs);
  } catch (e) { fails.push(String(e)); console.log(e); }
  await b.close(); proc.kill();
  console.log(fails.length ? 'FAILED: ' + fails.length : 'ALL PASS'); process.exit(fails.length ? 1 : 0);
})();
