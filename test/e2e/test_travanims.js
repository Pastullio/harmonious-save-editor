const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const { spawn, execFileSync } = require('child_process');
// "Save traveller animations for the developer" on the traveller's card (owner 2026-12-17), through the app, on a small
// made-up game archive. Needs python with hgpaktool and zstandard.
// Usage: node test/e2e/test_travanims.js <fixture dir from test/make_fixture.py> <scratch dir>
const [FX, SP] = process.argv.slice(2); const fails = []; const ok = (n, c, why) => { console.log((c ? 'PASS ' : 'FAIL ') + n + (c || why === undefined ? '' : '  ' + why)); if (!c) fails.push(n); };
(async () => {
  const cfg = path.join(SP, 'tacfg'), root = path.join(SP, 'taroot'), home = path.join(SP, 'tahome'), game = path.join(SP, 'tagame');
  for (const d of [cfg, root, home, game]) fs.rmSync(d, { recursive: true, force: true });
  fs.mkdirSync(path.join(root, 'st_76561198000000000'), { recursive: true }); fs.mkdirSync(path.join(home, 'Documents'), { recursive: true }); fs.mkdirSync(path.join(game, 'GAMEDATA', 'PCBANKS'), { recursive: true });
  for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync(path.join(FX, f), path.join(root, 'st_76561198000000000', f));
  const P = 'models/common/player/playercharacter/';
  const files = { [P + 'anims/walk_f.anim.mbin']: 40000, [P + 'anims/idle.anim.mbin']: 3000, [P + 'playercharacter/entities/playercharacter.entity.mbin']: 2000, 'models/planets/creatures/cow/walk.anim.mbin': 900 };
  const src = path.join(game, 'src'); for (const [n, s] of Object.entries(files)) { fs.mkdirSync(path.dirname(path.join(src, n)), { recursive: true }); fs.writeFileSync(path.join(src, n), require('crypto').randomBytes(s)); }
  const man = path.join(src, 'nmsarc.test.pak.manifest'); fs.writeFileSync(man, Object.keys(files).sort().map((n) => n + '\r\n').join(''));
  execFileSync('python3', ['-c', 'import sys\nfrom hgpaktool import HGPAKFile\nHGPAKFile.repack(sys.argv[1], sys.argv[2], True, "windows")', man, path.join(game, 'GAMEDATA', 'PCBANKS', 'NMSARC.Test.pak')]);
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', root, '-port', '48075'], { env: { ...process.env, HOME: home, XDG_CONFIG_HOME: cfg, HSE_BLENDER: '/nonexistent', HSE_GAME: game } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1400, height: 950 } });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  try {
    await p.goto(url); await p.evaluate(() => localStorage.setItem('hse-find-asked', '1'));
    await p.waitForSelector('.slot-row'); await p.click('.slot-row'); await p.waitForSelector('#app:not(.hidden)');
    await p.evaluate(() => { window.travellerGroups = travellerGroups = () => ['^HEAD_ASTBOT2', '^TORSO_VYK']; go('exosuit'); });
    await p.waitForSelector('#travAnims'); await p.evaluate(() => document.querySelector('#travAnims').click());
    const dir = path.join(home, 'Documents', 'Harmonious Save Editor', 'Exports'); let f = ''; for (let t = 0; t < 40 && !f; t++) { await p.waitForTimeout(250); f = fs.existsSync(dir) ? fs.readdirSync(dir).find((x) => /^Traveller animations for the developer .*\.zip$/.test(x)) || '' : ''; }
    ok('the button puts the zip in Exports', !!f);
    const list = JSON.parse(execFileSync('python3', ['-c', 'import sys,zipfile,json,hashlib\nz=zipfile.ZipFile(sys.argv[1])\nprint(json.dumps({n:hashlib.sha1(z.read(n)).hexdigest() for n in z.namelist()}))', path.join(dir, f)]).toString());
    const sha = (n) => require('crypto').createHash('sha1').update(fs.readFileSync(path.join(src, n))).digest('hex');
    ok('the traveller\'s animations and entity are in it, byte for byte', Object.keys(files).filter((n) => n.includes('/player/')).every((n) => list[n] === sha(n)), JSON.stringify(Object.keys(list)));
    ok('a creature\'s animation isn\'t; the zip says when the model couldn\'t be built', !list['models/planets/creatures/cow/walk.anim.mbin'] && !!list['about.txt'] && !!list['traveller not built.txt']);
    await p.waitForFunction(() => !document.querySelector('#travAnims') || !document.querySelector('#travAnims').disabled);
    await p.screenshot({ path: path.join(SP, 'travanims.png') });
    ok('no page errors', !errs.length, errs.join(' | '));
  } finally { await b.close(); proc.kill(); }
  console.log(fails.length ? `\n${fails.length} FAILED` : '\nALL PASS'); process.exit(fails.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
