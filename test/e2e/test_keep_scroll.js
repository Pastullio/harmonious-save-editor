// Moving an item keeps the page where it was (owner 2026-12-02: every drag in a cargo grid sent the page back to the top).
// Usage: node test/e2e/test_keep_scroll.js <dir with the synthetic fixture from test/make_fixture.py>
const { chromium } = require('/opt/npm-tools/node_modules/playwright');
const path = require('path');
const FX = process.argv[2]; const fails = []; const ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
(async () => {
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1440, height: 700 } });
  const errs = []; p.on('pageerror', (e) => errs.push(e.message));
  await p.goto('file://' + path.resolve(__dirname, '../../dist/nms-save-editor.html'));
  await p.setInputFiles('#filePick', [path.join(FX, 'save3.hg'), path.join(FX, 'mf_save3.hg')]); await p.waitForSelector('#app:not(.hidden)');
  for (const sec of ['exosuit', 'storage', 'freighter', 'ships']) {
    await p.evaluate((s) => go(s), sec); await p.waitForTimeout(500);
    // the last grid on the page with an item and an empty unlocked slot
    const pick = await p.evaluate(() => {
      const grids = [...document.querySelectorAll('#page .grid')].reverse();
      for (const gr of grids) { const has = gr.querySelector('.cell.has[draggable="true"]'), free = [...gr.querySelectorAll('.cell:not(.has)')].find((c) => !c.classList.contains('locked') && !c.classList.contains('off'));
        if (has && free) { has.id = 'kFrom'; free.id = 'kTo'; return true; } }
      return false;
    });
    if (!pick) { console.log(sec, ': no grid to drag in'); continue; }
    const want = await p.evaluate(() => { const m = $('#main'); $('#kFrom').scrollIntoView({ block: 'center' }); return m.scrollTop; });
    if (want < 50) { console.log(sec, ': page too short to scroll'); continue; }
    await p.dragAndDrop('#kFrom', '#kTo'); await p.waitForTimeout(300);
    const st = await p.evaluate(() => ({ top: $('#main').scrollTop, dirty: S.dirty }));
    ok(`${sec}: a drag keeps the page scrolled (${want} → ${st.top})`, st.dirty && Math.abs(st.top - want) < 40);
  }
  await p.evaluate(() => { $('#main').scrollTop = 300; go('overview'); });
  ok('going to another page still starts at the top', await p.evaluate(() => $('#main').scrollTop === 0));
  ok('no page errors', errs.length === 0); if (errs.length) console.log(errs);
  await b.close(); console.log(fails.length ? `\n${fails.length} FAILED` : '\nALL PASS'); process.exit(fails.length ? 1 : 0);
})();
