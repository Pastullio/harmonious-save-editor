const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const { spawn, execFileSync } = require('child_process');
// Turntable clips (owner 2026-12-29): a GIF and a video of a ship from the ship's page, written to Exports.
// Usage: node test/e2e/test_clip.js <fixture dir with save3.hg pair> <scratch dir> [screenshot dir]
const FX = process.argv[2], SP = process.argv[3], SHOTS = process.argv[4]; const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
(async () => {
  const cfg = path.join(SP, 'clipcfg'), root = path.join(SP, 'cliproot'), home = path.join(SP, 'cliphome'), acct = path.join(root, 'st_76561198000000000');
  for (const d of [cfg, root, home]) fs.rmSync(d, { recursive: true, force: true });
  fs.mkdirSync(acct, { recursive: true }); fs.mkdirSync(path.join(home, 'Documents'), { recursive: true });
  for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync(path.join(FX, f), path.join(acct, f));
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', root, '-port', '48077'], { env: { ...process.env, HOME: home, XDG_CONFIG_HOME: cfg, HSE_BLENDER: '/nonexistent', HSE_GAME: process.env.CLIP_GAME || '/nonexistent', HSE_OPEN_LOG: path.join(SP, 'clip-open.log') } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch({ args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
  const exports = path.join(home, 'Documents', 'Harmonious Save Editor', 'Exports');
  const newest = (ext) => { if (!fs.existsSync(exports)) return null; const f = fs.readdirSync(exports).filter((x) => x.endsWith(ext)); return f.length ? path.join(exports, f[0]) : null; };
  try {
    const q = await (await b.newContext({ viewport: { width: 1400, height: 950 } })).newPage(); const errs = []; q.on('pageerror', (e) => errs.push(e.message));
    await q.goto(url); await q.evaluate(() => { localStorage.setItem('hse-find-asked', '1'); localStorage.setItem('hse-cover-view', 'grid'); });
    await q.waitForSelector('.slot-row'); await q.click('.slot-row'); await q.waitForSelector('#app:not(.hidden)');
    await q.evaluate(() => { window.__toasts = []; const t = toast; toast = (m, ...a) => { window.__toasts.push(m); return t(m, ...a); }; });
    await q.evaluate(() => go('ships')); await q.waitForSelector('[data-k="clip"]');
    await q.click('[data-k="clip"]'); await q.waitForSelector('#clipCv');
    await q.waitForTimeout(1200);
    const lit = await q.evaluate(() => { const c = $('#clipCv'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 0; i < d.length; i += 4) if (d[i] + d[i + 1] + d[i + 2] > 60) n++; return n; });
    ok('the preview draws', lit > 1000);
    if (SHOTS) await q.screenshot({ path: path.join(SHOTS, 'clip.png') });
    const formats = await q.$$eval('[data-fmt]', (b) => b.map((x) => x.textContent));
    console.log('     formats: ' + formats.join(', '));
    // GIF, small and short
    await q.click('[data-fmt="gif"]'); await q.selectOption('#clipSize', '360'); await q.selectOption('#clipSecs', '4');
    await q.click('#dlgActs .btn.primary');
    for (let t = 0; t < 120 && !newest('.gif'); t++) await q.waitForTimeout(500);
    const gif = newest('.gif'); ok('a GIF lands in Exports', !!gif); if (!gif) console.log(await q.evaluate(() => window.__toasts.slice(-4)));
    if (gif) {
      const info = execFileSync('python3', ['-c', `import sys\nfrom PIL import Image\nim=Image.open(sys.argv[1]);n=0\ntry:\n  while True:\n    n+=1; im.seek(n)\nexcept EOFError: pass\nim.seek(0);im=im.convert('RGB');print(n,im.size[0],im.info.get('loop'),im.info.get('duration'),len(set(im.getdata())))`, gif]).toString().trim().split(' ');
      console.log('     gif: ' + info.join(' ') + ', ' + Math.round(fs.statSync(gif).size / 1024) + ' KB');
      ok('the GIF reads back: 60 frames, 360 px, looping, 15 fps', info[0] === '60' && info[1] === '360' && info[2] === '0' && info[3] === '70');
      ok('…in colour, not a blank picture', +info[4] > 50);
    }
    // a video, if this browser can record one
    if (formats.some((f) => /Video/.test(f))) {
      await q.click('[data-k="clip"]'); await q.waitForSelector('#clipCv'); await q.click('[data-fmt="video"]'); await q.selectOption('#clipSecs', '4');
      await q.click('#dlgActs .btn.primary');
      for (let t = 0; t < 60 && !(newest('.webm') || newest('.mp4')); t++) await q.waitForTimeout(500);
      const vid = newest('.webm') || newest('.mp4'); ok('a video lands in Exports', !!vid);
      if (vid) { const h = fs.readFileSync(vid); console.log('     video: ' + path.basename(vid) + ', ' + Math.round(h.length / 1024) + ' KB'); ok('…and is a real video file', h.length > 20000 && (h.readUInt32BE(0) === 0x1A45DFA3 || h.toString('latin1', 4, 8) === 'ftyp')); }
    }
    // the encoder alone: a known picture comes back the same
    const back = await q.evaluate(() => {
      const W = 8, H = 4, f = new ImageData(W, H), cols = [[255, 0, 0], [0, 255, 0], [0, 0, 255], [255, 255, 255]];
      for (let i = 0; i < W * H; i++) { const c = cols[i % 4]; f.data.set([...c, 255], i * 4); }
      return Array.from(gifEncode([f, f], W, H, 10));
    });
    fs.writeFileSync(path.join(SP, 'tiny.gif'), Buffer.from(back));
    const px = execFileSync('python3', ['-c', 'import sys\nfrom PIL import Image\nim=Image.open(sys.argv[1]).convert("RGB");print(list(im.getdata())[:4])', path.join(SP, 'tiny.gif')]).toString().trim();
    ok('the encoder keeps exact colours', px === '[(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]'); if (px.length) console.log('     ' + px);
    ok('no page errors', errs.length === 0); if (errs.length) console.log(errs);
  } catch (e) { fails.push(String(e)); console.log(e); }
  await b.close(); proc.kill();
  console.log(fails.length ? 'FAILED: ' + fails.length : 'ALL PASS'); process.exit(fails.length ? 1 : 0);
})();
