// Starships: the Maneuverability warning on corvettes above AGILE_SAFE. Usage: node test/e2e/test_agile_warn.js (uses /root/fl/fx, the owner's save; never committed)
const { chromium } = require('/opt/npm-tools/node_modules/playwright'); const path = require('path'); const fs = require('fs'); const { spawn } = require('child_process');
(async () => {
  const root = '/root/fl/agroot', home = '/root/fl/aghome', cfg = '/root/fl/agcfg';
  for (const d of [root, home, cfg]) fs.rmSync(d, { recursive: true, force: true });
  fs.mkdirSync(root + '/st_1', { recursive: true }); fs.mkdirSync(home + '/Documents', { recursive: true });
  for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync('/root/fl/fx/' + f, root + '/st_1/' + f);
  const proc = spawn('dist/hse-linux', ['-no-window', '-root', root, '-port', '48082'], { env: { ...process.env, HOME: home, XDG_CONFIG_HOME: cfg, HSE_BLENDER: '/nonexistent', HSE_GAME: '/nonexistent' } });
  const url = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1300, height: 1000 } }); const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  await p.addInitScript(() => localStorage.setItem('hse-find-asked', '1'));
  await p.goto(url); await p.waitForSelector('.slot-row'); await p.click('.slot-row'); await p.waitForSelector('#app:not(.hidden)');
  await p.evaluate(() => { const c = ships().find(({ s }) => isCorvetteEntry(s)); S.pick.ship = c.i; go('ships'); });
  await p.waitForSelector('[data-stat="^SHIP_AGILE"]');
  const vis = () => p.evaluate(() => { const b = document.querySelector('.agile-box'); return b.classList.contains('over') && /flight tests/.test(b.title); });
  const a = await vis(); await p.fill('[data-stat="^SHIP_AGILE"]', '25'); await p.dispatchEvent('[data-stat="^SHIP_AGILE"]', 'change'); const b2 = await vis();
  await p.waitForTimeout(700); await p.locator('.details-grid').nth(1).screenshot({ path: '/root/fl/agile.png' }); await p.fill('[data-stat="^SHIP_AGILE"]', '20'); await p.dispatchEvent('[data-stat="^SHIP_AGILE"]', 'change'); const c = await vis();
  console.log(a, b2, c, errs);
  await b.close(); proc.kill(); process.exit(!a && b2 && !c && !errs.length ? 0 : 1);
})();
