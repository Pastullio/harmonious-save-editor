// Camera mod (owner 2026-12-20): the Mods page writes GAMEDATA/MODS/HarmoniousDryDock_Camera with this PC's own
// GCCAMERAGLOBALS.GLOBAL.MBIN, changed as picked; Remove takes it away. The archive is a stand-in made by the test.
// Usage: node test/e2e/test_camera_mod.js <fixture dir from make_fixture.py> <PCBANKS with gccameraglobals.global.mbin> <scratch>
const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const { spawn } = require('child_process');
const [FX, BANKS, SP] = process.argv.slice(2).map((p) => path.resolve(p));
const R = SP + '/cammod', ACC = R + '/NMS/st_76561190000000001', game = R + '/game/GAMEDATA', mod = game + '/MODS/HarmoniousDryDock_Camera';
fs.rmSync(R, { recursive: true, force: true }); fs.mkdirSync(ACC, { recursive: true }); fs.mkdirSync(game + '/PCBANKS', { recursive: true }); fs.mkdirSync(R + '/home/Documents', { recursive: true });
for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync(FX + '/' + f, ACC + '/' + f);
for (const f of fs.readdirSync(BANKS)) fs.copyFileSync(path.join(BANKS, f), path.join(game, 'PCBANKS', f));
const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
const f32 = (b, p) => b.readFloatLE(0x20 + p);
(async () => {
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', R + '/NMS', '-port', '48081'],
    { env: { ...process.env, HOME: R + '/home', XDG_CONFIG_HOME: R + '/cfg', HSE_BLENDER: '/nonexistent', HSE_GAME: game + '/PCBANKS' } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1280, height: 900 } });
  await p.addInitScript(() => { if (!sessionStorage.getItem('hse-t')) { sessionStorage.setItem('hse-t', '1'); localStorage.setItem('hse-folds', JSON.stringify({ 'cam-choices': true, 'cam-turn': true, 'cam-corvDist': true, 'cam-shipDist': true, 'cam-reticle': true })); } });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  try {
    await p.goto(url); await p.waitForSelector('.slot-row'); await p.click('.slot-row'); await p.waitForSelector('#settingsBtn', { timeout: 60000 });
    // another mod that also changes the camera, and one that doesn't
    fs.mkdirSync(game + '/MODS/FarCam/GCDATA', { recursive: true }); fs.writeFileSync(game + '/MODS/FarCam/GCDATA/GCCAMERAGLOBALS.GLOBAL.MBIN', 'x');
    fs.mkdirSync(game + '/MODS/Clouds', { recursive: true }); fs.writeFileSync(game + '/MODS/Clouds/a.mbin', 'x');
    await p.click('#settingsBtn'); await p.waitForSelector('#rsCam'); await p.click('#rsCam');
    await p.waitForSelector('#modCam [data-cam="foot"]');
    ok('Settings opens the Mods page', await p.isVisible('[data-s="mods"][aria-current="page"]'));
    ok('the page lists the five choices', (await p.$$('[data-cam]')).length === 5);
    ok('no Remove before there is a mod', !(await p.$('[data-md="camoff"]')));
    ok('the clash with another camera mod is pointed out', /FarCam<\/b> also changes the camera/.test(await p.innerHTML('#modCam')));
    ok('the list counts the other mods', /2 other mods/.test(await p.textContent('[data-mod="folder"]')));
    await p.click('[data-mod="folder"]'); await p.waitForSelector('#modFolder');
    ok('the other mods are listed', /FarCam/.test(await p.textContent('#modFolder')) && /Clouds/.test(await p.textContent('#modFolder')));
    await p.click('[data-mod="cam"]'); await p.waitForSelector('#modCam [data-cam="foot"]');
    ok('the list names the mods', /Harmonious Lens/.test(await p.textContent('.mods-nav')) && /Silent Meditation/.test(await p.textContent('.mods-nav')) && /Way of Motion/.test(await p.textContent('.mods-nav')));
    for (const k of ['foot', 'ship', 'film']) await p.check(`[data-cam="${k}"]`);
    await p.$eval('#cmTurn', (r) => { r.value = '60'; r.dispatchEvent(new Event('input')); });
    ok('the box follows the slider', (await p.inputValue('#cmTurnN')) === '60');
    await p.fill('#cmTurnN', '45'); ok('typing moves the slider', (await p.inputValue('#cmTurn')) === '45');
    await p.fill('#cmTurnN', '500'); await p.press('#cmTurnN', 'Tab'); ok('a number past 100 is held to 100', (await p.inputValue('#cmTurnN')) === '100' && (await p.inputValue('#cmTurn')) === '100');
    await p.fill('#cmTurnN', '60'); await p.press('#cmTurnN', 'Tab');
    await p.evaluate(() => document.querySelectorAll('*').forEach((e) => { if (e.scrollTop) e.scrollTop = 0; })); await p.screenshot({ path: path.join(SP, 'mods-page.png') });
    await p.click('[data-md="camsave"]');
    await p.waitForFunction(() => /Harmonious Lens saved/.test(document.body.innerText), null, { timeout: 15000 });
    const file = mod + '/GCCAMERAGLOBALS.GLOBAL.MBIN';
    ok('the mod is written', fs.existsSync(file) && fs.existsSync(mod + '/cameramod.json'));
    const m = fs.readFileSync(file);
    ok('on foot looks 85° up and down', Math.abs(f32(m, 0x2570 + 0xE8) - 85) < 1e-3 && Math.abs(f32(m, 0x2570 + 0xEC) + 85) < 1e-3);
    ok('ship free look turns all the way round', Math.abs(f32(m, 0x4110 + 0x5C) - 180) < 1e-3);
    ok('the build camera flies 100 km', Math.abs(f32(m, 0x4D08) - 100000) < 1);
    ok('photo mode left alone', Math.abs(f32(m, 0x4F38) - 150) < 1e-3);
    ok('the ship turns at 60%', Math.abs(f32(m, 0x4110 + 0x50) - 0.6 * 10) < 1e-3 && Math.abs(f32(m, 0x4FA4) - 0.6 * 8) < 1e-3);
    // ship and corvette distances, free look range (owner 2026-12-23)
    ok('ship free look all the way round by default', Math.abs(f32(m, 0x4110 + 0x5C) - 180) < 1e-3);
    await p.waitForSelector('[data-md="camoff"]'); await p.waitForTimeout(300);
    const before = { cb: f32(m, 0x3340 + 0x1C), cu: f32(m, 0x3340 + 0xC4), sb: f32(m, 0x4110 + 0x1C), fb: f32(m, 0x2570 + 0x1C) };
    // folding boxes (owner 2026-12-23): closed until opened, the value on the title line, remembered
    ok('a slider box starts folded with its value on the title', await p.evaluate(() => { const d = document.querySelector('[data-sl="look"]'); return d && !d.open && /180°/.test(d.querySelector('summary').textContent); }));
    await p.click('[data-sl="look"] > summary'); await p.waitForTimeout(150);
    ok('…opens and is remembered', await p.evaluate(() => document.querySelector('[data-sl="look"]').open && JSON.parse(localStorage.getItem('hse-folds'))['cam-look'] === true));
    ok('the Camera box counts what is on', /\d of 5 on/.test(await p.textContent('[data-val="choices"]')));
    for (const [id, v] of [['cmCorv', '200'], ['cmShip', '150'], ['cmLook', '150']]) { await p.fill('#' + id + 'N', v); await p.press('#' + id + 'N', 'Tab'); }
    await p.click('[data-md="camsave"]');
    for (let i = 0; i < 80; i++) { try { if (Math.abs(f32(fs.readFileSync(file), 0x4110 + 0x5C) - 150) < 1e-3) break; } catch (_) {} await new Promise((r) => setTimeout(r, 250)); }
    await new Promise((r) => setTimeout(r, 300));
    const m2 = fs.readFileSync(file), near = (a, b) => Math.abs(a - b) < 1e-3 * Math.max(1, Math.abs(b));
    ok('the corvette camera sits twice as far back and up', near(f32(m2, 0x3340 + 0x1C), before.cb * 2) && near(f32(m2, 0x3340 + 0xC4), before.cu * 2));
    ok('other starships one and a half times', near(f32(m2, 0x4110 + 0x1C), before.sb * 1.5));
    ok('the on-foot camera stays', near(f32(m2, 0x2570 + 0x1C), before.fb));
    ok('free look reaches 150°', Math.abs(f32(m2, 0x4110 + 0x5C) - 150) < 1e-3);
    // reticle: hide the dot, a ready-made aiming circle, then your own picture (owner 2026-12-23)
    await p.waitForSelector('[data-md="camoff"]'); await p.waitForTimeout(300);
    ok('the reticle box offers the ready-made ones', (await p.$$('.cm-ret-tile img')).length >= 4);
    await p.check('input[name="cmDot"][value="hide"]'); await p.click('[data-ret="pic:harmonious"]');
    await p.locator('.cm-ret').screenshot({ path: path.join(SP, 'reticle-box.png') });
    const dotF = mod + '/TEXTURES/UI/HUD/CROSSHAIRS/BOLTCASTER.DOT.DDS', ringF = mod + '/TEXTURES/UI/HUD/CROSSHAIRS/SHIP/OUTERCROSSHAIRSMALL.DDS';
    await p.click('[data-md="camsave"]');
    for (let i = 0; i < 80 && !fs.existsSync(ringF); i++) await new Promise((r) => setTimeout(r, 250));
    await new Promise((r) => setTimeout(r, 300));
    const dotB = fs.existsSync(dotF) && fs.readFileSync(dotF), ringB = fs.existsSync(ringF) && fs.readFileSync(ringF);
    ok('the centre dot is see-through', dotB && dotB.length === 20628 && dotB.subarray(84, 88).toString() === 'DX10' && dotB.readUInt32LE(128) === 98);
    ok('the aiming circle is the Harmonious reticle', ringB && ringB.length === 82068 && ringB.readUInt32LE(128) === 98 && ringB.subarray(148).some((x) => x !== 0));
    ok('the camera settings stay in the mod', fs.existsSync(file));
    await p.waitForSelector('[data-md="camoff"]'); await p.waitForTimeout(300);
    ok('the choice is remembered', await p.isChecked('input[name="cmDot"][value="hide"]') && await p.isChecked('[data-ret="pic:harmonious"] input'));
    const pngPath = SP + '/my-reticle.png'; fs.copyFileSync(path.join(__dirname, '../../src/assets/reticles/aresmar.png'), pngPath);
    const fc = p.waitForEvent('filechooser'); await p.click('[data-ret="pic:own"]'); await (await fc).setFiles(pngPath);
    await p.waitForSelector('[data-ret="pic:own"] img');
    const t1 = fs.statSync(ringF).mtimeMs; await p.click('[data-md="camsave"]');
    for (let i = 0; i < 80; i++) { try { if (fs.statSync(ringF).mtimeMs !== t1) break; } catch (_) {} await new Promise((r) => setTimeout(r, 250)); }
    await new Promise((r) => setTimeout(r, 300));
    ok('your own picture goes in its place', JSON.parse(fs.readFileSync(mod + '/cameramod.json')).choice.ringKey === 'own');
    await p.click('[data-md="hudsample"]'); await p.waitForFunction(() => /HUD files for the developer|Send that zip|Couldn/.test(document.body.innerText), null, { timeout: 20000 });
    const ex = R + '/home/Documents/Harmonious Save Editor/Exports';
    ok('the HUD developer zip is saved', fs.existsSync(ex) && fs.readdirSync(ex).some((f) => /^HUD files for the developer .*\.zip$/.test(f)));
    // the dialog remembers, and Remove takes it away
    await p.waitForSelector('[data-md="camoff"]');
    ok('the page says it is on', /On/.test(await p.textContent('#modCam .mod-pill')));
    await p.click('[data-s="overview"]'); await p.click('[data-s="mods"]'); await p.waitForSelector('#modCam [data-cam="foot"]');
    ok('the choices are remembered', await p.isChecked('[data-cam="ship"]') && !(await p.isChecked('[data-cam="photo"]')) && (await p.inputValue('#cmTurn')) === '60');
    // Turn off all, then back on
    await p.click('[data-md="alloff"]'); await p.click('#dlgActs .btn.danger');
    await p.waitForFunction(() => /mods are off/.test(document.body.innerText), null, { timeout: 15000 });
    ok('Turn off all takes the camera mod away', !fs.existsSync(mod) && fs.existsSync(game + '/MODS/FarCam'));
    await p.waitForSelector('[data-md="allback"]'); await p.click('[data-md="allback"]');
    await p.waitForFunction(() => /back on/.test(document.body.innerText), null, { timeout: 15000 });
    for (let i = 0; i < 30 && !fs.existsSync(file); i++) await p.waitForTimeout(200);
    ok('Turn them back on puts it back as it was', fs.existsSync(file) && Math.abs(f32(fs.readFileSync(file), 0x4110 + 0x50) - 6) < 1e-3);
    await p.waitForSelector('[data-md="camoff"]'); await p.click('[data-md="camoff"]');
    await p.waitForFunction(() => /Harmonious Lens removed/.test(document.body.innerText), null, { timeout: 15000 });
    ok('Remove takes the folder away', !fs.existsSync(mod));
    // a folder DryDock didn't make is left alone
    fs.mkdirSync(mod, { recursive: true }); fs.writeFileSync(mod + '/someone-elses.txt', 'x');
    const r = await p.evaluate(async () => { try { await api('/api/cameramod', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"foot":true}' }); return 'written'; } catch (e) { return e.message; } });
    ok('a folder DryDock didn\'t make is refused', /wasn't made by DryDock/.test(r) && fs.existsSync(mod + '/someone-elses.txt'));
    ok('no page errors', errs.length === 0); if (errs.length) console.log(errs);
  } catch (e) { console.log(e); fails.push('crash'); }
  await b.close(); proc.kill();
  console.log(fails.length ? 'FAILED: ' + fails.join(', ') : 'ALL PASS'); process.exit(fails.length ? 1 : 0);
})();
