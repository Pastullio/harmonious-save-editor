// The traveller gallery site (service/gallery, owner 2026-12-06): Get my traveller → code → post (with or without a
// screenshot) → gallery → copy, report, remove; the admin page approves pictures, hides and puts back. The Netlify
// functions run here in-process on a stand-in for Netlify Blobs; the pages are the built ones in service/gallery/public.
// Usage: node test/e2e/test_gallery.js <dir with the synthetic fixture from test/make_fixture.py>
const { chromium } = require('/opt/npm-tools/node_modules/playwright');
const fs = require('fs'), path = require('path'), http = require('http'), zlib = require('zlib'), C = require('../../src/codec.js');
const FX = process.argv[2], fails = [], ok = (n, c) => { console.log((c ? 'PASS ' : 'FAIL ') + n); if (!c) fails.push(n); };
const PUB = path.resolve(__dirname, '../../service/gallery/public'), FN = path.resolve(__dirname, '../../service/gallery/netlify/functions');
const ADMIN = 'admin-key-for-the-test-123';

// a stand-in for Netlify Blobs' store
class Store {
  constructor() { this.m = new Map(); }
  async get(k, o = {}) { const v = this.m.get(k); if (!v) return null; return o.type === 'json' ? JSON.parse(v.data) : o.type === 'arrayBuffer' ? v.data.buffer.slice(v.data.byteOffset, v.data.byteOffset + v.data.length) : String(v.data); }
  async getWithMetadata(k, o) { const v = this.m.get(k); return v ? { data: await this.get(k, o), metadata: v.meta } : null; }
  async set(k, data, o = {}) { this.m.set(k, { data: Buffer.from(data), meta: o.metadata || {} }); }
  async setJSON(k, v) { this.m.set(k, { data: Buffer.from(JSON.stringify(v)), meta: {} }); }
  async delete(k) { this.m.delete(k); }
  async list({ prefix = '' } = {}) { return { blobs: [...this.m.keys()].filter((k) => k.startsWith(prefix)).map((key) => ({ key })) }; }
}
// a share code for a made-up traveller, built the way DryDock does
const codeFor = (name, groups, cols = [[0.1, 0.5, 0.9, 1]]) => 'HDT1:' + zlib.deflateRawSync(Buffer.from(JSON.stringify({ v: 1, n: name, g: groups, c: cols.map((c, i) => ['SKIN' + i, 'PRIMARY', ...c]), t: [] }))).toString('base64').replace(/=+$/, '');

(async () => {
  globalThis.__HDT_STORE = new Store();
  // a stand-in for the owner's Discord webhook: what would have been posted
  const pings = [];
  const hook = http.createServer(async (req, res) => { const chunks = []; for await (const c of req) chunks.push(c); pings.push(Buffer.concat(chunks).toString('latin1')); res.writeHead(204); res.end(); });
  await new Promise((r) => hook.listen(0, '127.0.0.1', r)); process.env.NOTIFY_TEST_HOOK = 'http://127.0.0.1:' + hook.address().port;
  process.env.ADMIN_TOKEN = ADMIN; delete process.env.HOLD_PICTURES; process.env.MADE_EARLIER = '0';   // counts below start from nothing
  const fns = {}; for (const n of ['post', 'posts', 'img', 'report', 'remove', 'admin', 'manage', 'stats']) fns['/api/' + n] = (await import(path.join(FN, n + '.mjs'))).default;
  const TYPES = { '.html': 'text/html; charset=utf-8', '.webp': 'image/webp', '.js': 'text/javascript', '.css': 'text/css' };
  const server = http.createServer(async (req, res) => {
    const u = new URL(req.url, 'http://x');
    if (fns[u.pathname]) {
      const chunks = []; for await (const c of req) chunks.push(c);
      const r = await fns[u.pathname](new Request('http://localhost' + req.url, { method: req.method, headers: req.headers, body: req.method === 'GET' ? undefined : Buffer.concat(chunks) }), { ip: req.headers['x-test-ip'] || '10.0.0.1' });
      res.writeHead(r.status, Object.fromEntries(r.headers)); res.end(Buffer.from(await r.arrayBuffer())); return;
    }
    const f = path.join(PUB, u.pathname === '/' ? 'index.html' : u.pathname);
    if (!f.startsWith(PUB) || !fs.existsSync(f)) { res.statusCode = 404; res.end(); return; }
    res.writeHead(200, { 'content-type': TYPES[path.extname(f)] || 'application/octet-stream' }); res.end(fs.readFileSync(f));
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const SITE = 'http://127.0.0.1:' + server.address().port;
  const api = (p, body, ip = '10.9.9.9', headers = {}) => fetch(SITE + p, body ? { method: 'POST', headers: { 'content-type': 'application/json', 'x-test-ip': ip, ...headers }, body: JSON.stringify(body) } : { headers: { 'x-test-ip': ip, ...headers } });

  // the save: the synthetic one with a traveller look, plus an older slot
  const save = C.readSave(fs.readFileSync(path.join(FX, 'save3.hg'))), root = save.json;
  const M = require('../../vendor/libnom/mapping_mbincompiler.json').Mapping, O = {}; for (const x of M) if (!(x.Value in O)) O[x.Value] = x.Key;
  const obfJSON = (o) => JSON.stringify(o).replace(/"([A-Za-z]+)":/g, (m, k) => (O[k] ? JSON.stringify(O[k]) + ':' : m));
  const ccd = C.parseJSON(obfJSON({ v: [{ CustomData: { DescriptorGroups: ['^HEAD_ASTBOT2', '^TORSO_VYK', '^LEGS_VYK'], PaletteID: '^', Colours: [{ Palette: { Palette: '^SKIN', ColourAlt: '^PRIMARY' }, Colour: [0.0745, 0.4313, 0.8313, 1] }, { Palette: { Palette: '^CLOTH', ColourAlt: '^ALTERNATIVE1' }, Colour: [0.9, 0.12, 0.33, 1] }], TextureOptions: [] } }] })).get('v');
  const ps = root.get(O.BaseContext) instanceof Map ? root.get(O.BaseContext).get(O.PlayerStateData) : root.get(O.PlayerStateData); ps.set(O.CharacterCustomisationData, ccd);
  const out = path.join(FX, 'gallery'); fs.rmSync(out, { recursive: true, force: true }); fs.mkdirSync(out, { recursive: true });
  fs.writeFileSync(path.join(out, 'save3.hg'), C.writeSave(save).data); fs.copyFileSync(path.join(FX, 'mf_save3.hg'), path.join(out, 'mf_save3.hg'));
  fs.copyFileSync(path.join(FX, 'save3.hg'), path.join(out, 'save2.hg')); const old = new Date(Date.now() - 864e5 * 3); fs.utimesSync(path.join(out, 'save2.hg'), old, old);

  const b = await chromium.launch(), ctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
  await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: SITE });
  const p = await ctx.newPage(), errs = []; p.on('pageerror', (e) => errs.push(e.message)); p.on('dialog', (d) => d.accept());
  await p.goto(SITE + '/'); await p.waitForFunction(() => document.querySelector('#code').value.startsWith('HDT1:'));
  ok('the front page opens on the example, nothing to post yet', await p.isHidden('#postbox'));
  const [chooser] = await Promise.all([p.waitForEvent('filechooser'), p.click('#getBtn')]);
  await p.waitForTimeout(200);
  ok('Get my traveller copies the save folder and says what to do', /HelloGames[\\/]NMS$/.test(await p.evaluate(() => navigator.clipboard.readText())) && /address is copied/.test(await p.textContent('#howto')) && await p.isVisible('#howto'));
  await chooser.setFiles(['mf_save3.hg', 'save2.hg', 'save3.hg'].map((f) => path.join(out, f)));   // Ctrl+A in the folder
  await p.waitForFunction(() => /Your traveller/.test(document.querySelector('#tag').textContent), null, { timeout: 15000 });
  ok('picks the newest save of everything selected', /save3\.hg, your newest save/.test(await p.textContent('#status')) && /3 parts/.test(await p.textContent('#facts')));
  ok('…and offers to post it', await p.isVisible('#postbox') && await p.isVisible('#postBtn'));
  ok('the card\'s name starts as the save\'s, and can be changed before posting', (await p.inputValue('#pbNameIn')) === 'Traveller');
  ok('posting comes first: the post box sits above the copy buttons, which step back', await p.evaluate(() => { const pb = document.querySelector('#postbox'), cp = document.querySelector('#copyPost'); return !!(pb.compareDocumentPosition(cp) & Node.DOCUMENT_POSITION_FOLLOWING) && !cp.classList.contains('main'); }) && await p.isVisible('#orcopy'));
  await p.waitForFunction(() => !document.querySelector('#tally').hidden);
  ok('the page counts the traveller made (only a hash kept) and shows the tally', /^1 traveller made, 0 shared/.test(await p.getAttribute('#tally', 'aria-label')) && (await (await api('/api/stats')).json()).made === 1);
  // the Galactic registry (owner 2026-12-08): at the top beside the site's links, digit tiles with the leading zeros dimmed
  await p.waitForTimeout(1300);
  const reg = await p.evaluate(() => ({ inNav: !!document.querySelector('nav.top #tally'), made: [...document.querySelectorAll('#ctrMade .d')].map((x) => x.textContent).join(''), ghosts: document.querySelectorAll('#ctrMade .d.ghost').length, shared: [...document.querySelectorAll('#ctrShared .d')].map((x) => x.textContent).join(''), words: document.querySelector('#tally').textContent }));
  ok('the counter sits in the top bar as a Galactic registry: 0001 travellers, 00 shared', reg.inNav && reg.made === '0001' && reg.ghosts === 3 && reg.shared === '00' && /Galactic registry/i.test(reg.words) && /Gallery/i.test(reg.words));
  await p.screenshot({ path: path.join(out, 'registry.png'), clip: { x: 0, y: 0, width: 1280, height: 200 } });
  await api('/api/stats', { code: await p.inputValue('#code') });
  ok('the same look counts once', (await (await api('/api/stats')).json()).made === 1);
  const myCode = await p.inputValue('#code');
  await p.click('#picTabs button[data-pic="dd"]');
  ok('Picture from DryDock shows the steps and its own buttons, not Post', await p.isHidden('#postBtn') && /Post to the gallery/.test(await p.textContent('.ddsteps')) && await p.isVisible('[data-picpane="dd"] a.btn.main'));
  await p.click('#picTabs button[data-pic="none"]');
  ok('…and Colour card brings Post back', await p.isVisible('#postBtn'));
  // with a screenshot: refused until the box is ticked
  const shot = path.join(out, 'shot.png'); await p.screenshot({ path: shot, clip: { x: 0, y: 0, width: 640, height: 800 } });
  await p.click('#picTabs button[data-pic="shot"]'); await p.setInputFiles('#shot', shot); await p.waitForSelector('#shotPrev:not([hidden])');
  await p.click('#postBtn'); await p.waitForTimeout(150);
  ok('a screenshot needs the box ticked', /Tick the box/.test(await p.textContent('#postStatus')));
  await p.check('#shotOk'); await p.click('#postBtn'); await p.waitForFunction(() => /Posted/.test(document.querySelector('#postStatus').textContent));
  ok('posted, with a link to the gallery and the picture waiting for a check', /checked/.test(await p.textContent('#postStatus')) && await p.isVisible('#postStatus a[href^="gallery.html#t="]'));
  const mine = await p.evaluate(() => JSON.parse(localStorage.getItem('hdt-my-posts')));
  ok('this browser keeps the key to remove it', mine.length === 1 && mine[0].key && mine[0].name === 'Traveller');
  const id = mine[0].id, stored = await globalThis.__HDT_STORE.get('posts/' + id, { type: 'json' });
  ok('the screenshot was shrunk to WebP (no photo data kept)', (await globalThis.__HDT_STORE.getWithMetadata('img/' + id, { type: 'arrayBuffer' })).metadata.type === 'image/webp' && stored.pic === 'waiting' && !JSON.stringify(stored).includes('10.0.0.1'));
  ok('the owner gets a Discord message with the picture to approve', pings.length >= 1 && /was posted on the website with a picture waiting for your approval/.test(pings[0]) && /admin\.html/.test(pings[0]) && /filename="picture\.webp"/.test(pings[0]) && /RIFF/.test(pings[0]));
  const again = await (await api('/api/post', { code: myCode })).json();
  ok('the same look again is "already in the gallery"', again.already === true && again.id === id && !again.key);
  ok('a waiting picture isn\'t shown to anyone', (await api('/api/img?id=' + id)).status === 404);
  // the poster's private manage link
  const mhref = await p.getAttribute('#postStatus .mlink a', 'href');
  ok('posting gives a private manage link', mhref === `manage.html#t=${id}&k=${encodeURIComponent(mine[0].key)}`);
  const mg = await ctx.newPage(); mg.on('pageerror', (e) => errs.push('manage: ' + e.message)); mg.on('dialog', (d) => d.accept());
  await mg.goto(SITE + '/' + mhref); await mg.waitForSelector('#main:not([hidden])');
  ok('the manage page opens on this traveller', (await mg.inputValue('#name')) === 'Traveller' && /waiting to be checked/.test(await mg.textContent('#picState')));
  await mg.fill('#name', 'Pastu<b>llio</b>'); await mg.fill('#by', 'Chris'); await mg.click('#save'); await mg.waitForFunction(() => /Saved/.test(document.querySelector('#status').textContent));
  const renamed = (await (await api('/api/posts')).json()).posts.find((x) => x.id === id);
  ok('rename and credit change the gallery card (markup dropped)', renamed && renamed.name === 'Pastullio' && renamed.by === 'Chris');
  const wrongKey = await mg.evaluate(async (i) => (await fetch('api/manage', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ id: i, key: 'guessing', action: 'save', name: 'Hacked' }) })).status, id);
  ok('a wrong key changes nothing', wrongKey === 403 && (await (await api('/api/posts')).json()).posts.find((x) => x.id === id).name === 'Pastullio');
  const pings0 = pings.length;
  await mg.setInputFiles('#pic', shot); await mg.waitForSelector('#prev:not([hidden])'); await mg.check('#picOk'); await mg.click('#upload'); await mg.waitForFunction(() => /new picture is up/.test(document.querySelector('#status').textContent));
  ok('a new picture waits for a check and tells the owner', (await globalThis.__HDT_STORE.get('posts/' + id, { type: 'json' })).pic === 'waiting' && pings.length === pings0 + 1 && /changed with its manage link/.test(pings[pings.length - 1]));
  await mg.goto(SITE + '/manage.html#t=' + id + '&k=nope'); await mg.reload(); await mg.waitForSelector('#none:not([hidden])');
  ok('a wrong link says so', /isn't valid any more/.test(await mg.textContent('#none')));

  // the gallery
  const g = await ctx.newPage(); g.on('pageerror', (e) => errs.push(e.message)); g.on('dialog', (d) => d.accept());
  await g.goto(SITE + '/gallery.html#t=' + id); await g.waitForSelector('.card');
  ok('Show more is hidden when everything is shown', await g.isHidden('#more'));
  ok('the card says the picture is waiting, as the poster\'s own', /Your picture is waiting for approval/.test(await g.textContent(`#t-${id} .wait`)));
  ok('the gallery shows the traveller as a colour card until the picture is checked', await g.isVisible(`#t-${id}.hl .bands`) && (await g.textContent('#count')) === '1 traveller');
  ok('the stats say one made, one shared', JSON.stringify(await (await api('/api/stats')).json()) === JSON.stringify({ made: 1, shared: 1 }));
  await g.click(`#t-${id} [data-a="copy"]`); await g.waitForTimeout(150);
  await g.click(`#t-${id} summary`);
  ok('your own card offers Manage my traveller', await g.isVisible(`#t-${id} [data-a="manage"]`)); await g.click(`#t-${id} summary`);
  ok('Copy code copies the code and says where to paste it', (await g.evaluate(() => navigator.clipboard.readText())) === myCode && /Shared travellers/.test(await g.textContent('#toast')));

  // admin
  const a = await ctx.newPage(); a.on('pageerror', (e) => errs.push(e.message)); a.on('dialog', (d) => d.accept());
  await a.goto(SITE + '/admin.html'); await a.fill('#tok', 'wrong-key-wrong-key'); await a.click('#login button[type=submit]'); await a.waitForTimeout(200);
  ok('the admin page refuses a wrong key', /Wrong admin key/.test(await a.textContent('#msg')) && await a.isHidden('#main'));
  await a.fill('#tok', ADMIN); await a.click('#login button[type=submit]'); await a.waitForSelector('#main:not([hidden])');
  await a.waitForFunction(() => document.querySelector('.row img') && document.querySelector('.row img').naturalWidth > 0);
  ok('it lists the picture waiting, and shows it', (await a.textContent('#nWaiting')) === '1' && await a.isVisible('.row [data-a="approve"]'));
  await a.click('#tabs [data-v="all"]');
  await a.click(`.row[data-id="${id}"] [data-a="newkey"]`); await a.waitForSelector('.mk code');
  const nk = new URL(await a.textContent('.mk code')), newKey = new URLSearchParams(nk.hash.slice(1)).get('k');
  ok('the admin makes a manage link to hand out', nk.pathname === '/manage.html' && newKey && newKey !== mine[0].key);
  const oldStatus = (await api(`/api/manage?id=${id}&key=${encodeURIComponent(mine[0].key)}`)).status, newStatus = (await api(`/api/manage?id=${id}&key=${encodeURIComponent(newKey)}`)).status;
  ok('…and the old link stops working', oldStatus === 403 && newStatus === 200);
  await p.evaluate(([i, k]) => { const l = JSON.parse(localStorage.getItem('hdt-my-posts')); l[0].key = k; localStorage.setItem('hdt-my-posts', JSON.stringify(l)); }, [id, newKey]);
  await a.click('#tabs [data-v="waiting"]');
  await a.click('.row [data-a="approve"]'); await a.waitForFunction(() => /done/.test(document.querySelector('#msg').textContent));
  ok('approved: the picture is public now', (await api('/api/img?id=' + id)).status === 200);
  await g.reload(); await g.waitForFunction((i) => { const im = document.querySelector(`#t-${i} img`); return im && im.complete && im.naturalWidth > 0; }, id);
  ok('the gallery shows the screenshot, and the waiting note is gone', !(await g.$(`#t-${id} .wait`)));

  // reports: three people hide it; the owner puts it back and further reports don't hide it again
  for (const ip of ['1.1.1.1', '2.2.2.2']) await api('/api/report', { id, reason: 'name' }, ip);
  await api('/api/report', { id, reason: 'name' }, '2.2.2.2');   // the same person twice counts once
  ok('two reports leave it up', (await (await api('/api/posts')).json()).total === 1);
  await g.click(`#t-${id} summary`); await g.click(`#t-${id} [data-a="report"]`); await g.check('#rep input[value="picture"]'); await g.fill('#repNote', 'not ok'); await g.click('#repSend'); await g.waitForTimeout(250);
  ok('hiding by reports tells the owner too', pings.some((x) => /reported 3 times and is hidden/.test(x)));
  ok('the third report (from the page) hides it', /Thanks/.test(await g.textContent('#toast')) && (await (await api('/api/posts')).json()).total === 0);
  await a.click('#tabs [data-v="hidden"]'); await a.click('#out'); await a.fill('#tok', ADMIN); await a.click('#login button[type=submit]'); await a.waitForSelector('#main:not([hidden])');
  await a.click('#tabs [data-v="hidden"]');
  ok('admin sees it hidden with the reasons', (await a.textContent('#nHidden')) === '1' && /Picture: not ok/.test(await a.textContent('.reports')));
  await a.click('.row [data-a="show"]'); await a.waitForFunction(() => /done/.test(document.querySelector('#msg').textContent));
  for (const ip of ['3.3.3.3', '4.4.4.4', '5.5.5.5']) await api('/api/report', { id, reason: 'spam' }, ip);
  ok('put back, and a pile of new reports doesn\'t hide it again', (await (await api('/api/posts')).json()).total === 1);

  // what the service refuses
  const bad = await api('/api/post', { code: 'HDT1:AAAAAAAAAAAA' });
  ok('a damaged code is refused plainly', bad.status === 400 && /damaged/.test((await bad.json()).error));
  ok('a code with markup in a part name is refused', (await api('/api/post', { code: codeFor('X', ['HEAD<script>']) })).status === 400);
  const evil = await (await api('/api/post', { code: codeFor('<b>Evil</b>‮Name', ['HEAD_GEK']) }, '7.7.7.7')).json();
  ok('names lose markup and direction marks', (await globalThis.__HDT_STORE.get('posts/' + evil.id, { type: 'json' })).name === 'EvilName');
  ok('a picture that isn\'t an image is refused', (await api('/api/post', { code: codeFor('Pic', ['HEAD_GEK']), picture: Buffer.from('<svg onload=alert(1)>' + 'x'.repeat(100)).toString('base64'), ok: true }, '7.7.7.7')).status === 400);
  let codes = 0; for (let k = 0; k < 7; k++) { const r = await api('/api/post', { code: codeFor('Rate' + k, ['HEAD_GEK', 'TORSO_' + k]) }, '8.8.8.8'); if (r.status === 200) codes++; else ok('the 7th post in an hour from one place is refused', r.status === 429); }
  ok('six posts an hour from one place are fine', codes === 6);
  // a colour card first, then the same look with a picture (DryDock after the website): the picture joins the card
  const tiny = fs.readFileSync(shot).toString('base64'), cc = codeFor('Later', ['HEAD_KORVAX']);
  const first = await (await api('/api/post', { code: cc }, '6.6.6.6')).json();
  const add = await (await api('/api/post', { code: cc, picture: tiny, ok: true, from: 'drydock' }, '6.6.6.7')).json();
  const ap = await globalThis.__HDT_STORE.get('posts/' + first.id, { type: 'json' });
  ok('…and that tells the owner too', pings.some((x) => /A picture for \*\*Later\*\* is waiting for your approval \(added from DryDock\)/.test(x)));
  ok('a picture for a card without one is added, waiting for a check', add.added === true && add.picture === 'waiting' && ap.pic === 'waiting' && ap.from === 'drydock');
  const again2 = await (await api('/api/post', { code: cc, picture: tiny, ok: true }, '6.6.6.8')).json();
  ok('…but never replaces one already there', again2.already === true && !again2.added);
  ok('a picture still needs the box ticked when added', (await api('/api/post', { code: codeFor('Later2', ['HEAD_GEK']), picture: tiny }, '6.6.6.9')).status === 400);
  await api('/api/admin', { action: 'approve', id: first.id }, '1.1.1.1', { authorization: 'Bearer ' + ADMIN });
  await g.goto(SITE + '/gallery.html#t=' + first.id); await g.waitForFunction((i) => { const im = document.querySelector(`#t-${i} img`); return im && im.complete && im.naturalWidth > 0; }, first.id);
  const badge = await g.evaluate((i) => { const a = document.querySelector(`#t-${i} .art`).getBoundingClientRect(), b = document.querySelector(`#t-${i} .badge`).getBoundingClientRect(); return { below: b.top > a.top + a.height * 0.8, small: b.height < 24 && b.width < a.width * 0.75, whole: getComputedStyle(document.querySelector(`#t-${i} img`)).objectFit === 'contain' }; }, first.id);
  ok('Drawn by DryDock is a small tag in the bottom corner, and the picture shows whole', badge.below && badge.small && badge.whole);
  await (await g.$(`#t-${first.id}`)).screenshot({ path: path.join(out, 'drydock-card.png') });
  await api('/api/admin', { action: 'delete', id: first.id }, '1.1.1.1', { authorization: 'Bearer ' + ADMIN });
  ok('removing someone else\'s post is refused', (await api('/api/remove', { id, key: 'guess' })).status === 403);
  ok('admin pictures need the key', (await api('/api/admin?img=' + id)).status === 401);
  ok('posts never show who posted or the key', !/keyHash|"who"/.test(JSON.stringify(await (await api('/api/posts')).json())));
  const rb = await (await api('/api/admin', { action: 'rebuild' }, '1.1.1.1', { authorization: 'Bearer ' + ADMIN })).json();
  ok('the admin can rebuild the list', rb.count === 8 && (await (await api('/api/posts')).json()).total === 8);
  const s = await (await api('/api/posts?q=rate3')).json();
  ok('search by name', s.total === 1 && s.posts[0].name === 'Rate3');

  // the poster removes their own from the gallery
  await g.goto(SITE + '/gallery.html#t=' + id); await g.waitForSelector(`#t-${id}`);
  await g.click(`#t-${id} summary`); await g.click(`#t-${id} [data-a="remove"]`); await g.waitForTimeout(300);
  ok('Remove my traveller takes it out', !(await g.$(`#t-${id}`)) && (await (await api('/api/posts')).json()).total === 7 && !(await globalThis.__HDT_STORE.get('img/' + id)));
  ok('…and only shows on your own', !(await g.$('[data-a="remove"]')));
  // someone else's card (or yours from DryDock): "This is mine" says where the manage link is
  await g.click('.card summary'); await g.click('.card [data-a="mine"]'); await g.waitForSelector('#own[open]');
  ok('"This is mine" says where to rename it: DryDock\'s Share, or the browser it was posted from', /Traveller › Share/.test(await g.textContent('#own')) && /Manage my gallery card/.test(await g.textContent('#own')));
  await g.click('#own button'); await g.waitForSelector('#own:not([open])', { state: 'attached' });

  // owner 2026-12-07 (Jaina posted from DryDock and couldn't rename it): a card can have its own name, cleaned like the code's
  const named = await (await api('/api/post', { code: codeFor('SaveName', ['HEAD_GEK', 'TORSO_NAMED']), name: 'Iteration <i>J-0</i>' }, '7.7.7.8')).json();
  ok('a post can give the card its own name (markup dropped)', (await globalThis.__HDT_STORE.get('posts/' + named.id, { type: 'json' })).name === 'Iteration J-0');
  // DryDock's Traveller › Share › Post to the gallery: through the app, marked as DryDock's, with the remove key in the link
  const { spawn } = require('child_process'), T = path.join(out, 'app'), aroot = path.join(T, 'root'), st = path.join(aroot, 'st_76561198000000000');
  fs.mkdirSync(st, { recursive: true }); fs.mkdirSync(path.join(T, 'home'), { recursive: true });
  for (const f of ['save3.hg', 'mf_save3.hg']) fs.copyFileSync(path.join(out, f), path.join(st, f));
  const proc = spawn(path.join(__dirname, '../../dist/hse-linux'), ['-no-window', '-root', aroot, '-port', '48077'], { env: { ...process.env, HOME: path.join(T, 'home'), XDG_CONFIG_HOME: path.join(T, 'cfg'), HSE_BLENDER: '/nonexistent', HSE_GALLERY_URL: SITE } });
  const appUrl = await new Promise((res) => proc.stdout.on('data', (d) => res(String(d).trim())));
  await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: new URL(appUrl).origin });
  const d = await ctx.newPage(); d.on('pageerror', (e) => errs.push('app: ' + e.message));
  await d.goto(appUrl); await d.waitForSelector('.slot-row'); await d.click('.slot-row'); await d.waitForSelector('#app:not(.hidden)');
  await d.click('nav button[data-s="exosuit"]'); d.evaluate(() => travellerShareCode()).catch(() => {}); await d.waitForSelector('#tsPost');
  ok('DryDock\'s Share offers Post to the gallery', (await d.textContent('#tsPost')) === 'Post to the gallery');
  // DryDock's share codes count in the registry too (owner 2026-12-08), through the app, each look once
  const before = (await (await api('/api/stats')).json()).made, drycode = codeFor('DryMade', ['HEAD_GEK', 'TORSO_DRY']);
  const viaApp = await d.evaluate(async (c) => { const one = async () => (await (await api('/api/gallery/made', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: c }) })).json()).made; return [await one(), await one(), GALLERY_MADE.size >= 1]; }, drycode).catch((e) => [e.message]);
  ok('a code made in DryDock counts once in travellers made, and Share sends its own', viaApp[0] === before + 1 && viaApp[1] === before + 1 && viaApp[2] === true);
  delete process.env.MADE_EARLIER;
  ok('the count starts with the 8 made before DryDock was counted', (await (await api('/api/stats')).json()).made === before + 1 + 8);
  process.env.MADE_EARLIER = '0';
  await d.click('#tsPost'); await d.waitForSelector('#tgPost'); await d.waitForFunction(() => !document.querySelector('#tgPic .live-dot'));
  ok('without the game files it posts without a picture, and says so', await d.isDisabled('#tgWithPic') && /needs the game files/.test(await d.textContent('#tgPic')));
  ok('DryDock\'s post dialog has the name, ready to change', (await d.inputValue('#tgName')) === 'Traveller');
  await d.fill('#tgName', 'Iteration J-0');
  await d.click('#tgPost'); await d.waitForSelector('#tgNote a');
  const link = await d.getAttribute('#tgNote a', 'href'), did = /#t=([0-9a-f]{12})&k=/.exec(link);
  ok('posted through the app: the link opens the gallery with the remove key', link.startsWith(SITE + '/gallery.html#t=') && !!did && /Posted!/.test(await d.textContent('#tgNote')));
  const dp = did && await globalThis.__HDT_STORE.get('posts/' + did[1], { type: 'json' });
  ok('DryDock\'s note gives the manage link and keeps it', /manage\.html#t=/.test(await d.getAttribute('#tgNote .small-print a', 'href')) && (await d.evaluate(() => JSON.parse(localStorage.getItem('hse-gallery-posts'))[0].code)) === myCode);
  await d.keyboard.press('Escape'); await d.waitForTimeout(200); d.evaluate(() => travellerShareCode()).catch(() => {}); await d.waitForSelector('#tsPost');
  ok('…and Share then offers Manage my gallery card', await d.isVisible('#tsManage'));
  ok('the gallery has it as DryDock\'s, with the same code DryDock makes', dp && dp.from === 'drydock' && dp.code === myCode);
  ok('…under the name typed in DryDock', dp && dp.name === 'Iteration J-0');
  await g.goto(link); await g.waitForSelector(`#t-${did[1]}.hl`);
  ok('opening that link highlights it and this browser may remove it', !!(await g.$(`#t-${did[1]} [data-a="remove"]`)) && !/&k=/.test(await g.evaluate(() => location.hash)));
  // Shared travellers: the gallery is a tab in DryDock; one from there can be kept; one from My list goes up with a credit
  await d.keyboard.press('Escape'); await d.waitForTimeout(200);
  await d.evaluate(() => navigator.clipboard.writeText('nothing'));
  d.evaluate(() => sharedTravellersDialog()).catch(() => {});
  await d.waitForSelector('#stList .st-gal');
  const galNames = await d.$$eval('#stList .st-gal b', (l) => l.map((x) => x.textContent));
  ok('Shared travellers opens on the gallery\'s travellers', (await d.getAttribute('.st-tabs [data-tab="gallery"]', 'aria-pressed')) === 'true' && galNames.includes('Rate3') && galNames.length >= 6);
  await d.fill('#stFind', 'rate5'); await d.waitForFunction(() => document.querySelectorAll('#stList .st-gal').length === 1);
  ok('…with a search by name', (await d.textContent('#stList .st-gal b')) === 'Rate5');
  await d.click('#stList .st-gal'); await d.waitForSelector('#stView [data-st="keep"]');
  ok('a gallery traveller shows with Add to Blender and Keep in my list', /from the gallery/.test(await d.textContent('#stView')) && await d.isVisible('#stView [data-st="blender"]'));
  await d.click('#stView [data-st="keep"]'); await d.click('.st-tabs [data-tab="mine"]');
  ok('Keep puts it in My list', (await d.textContent('#stList')).includes('Rate5') && /\(1\)/.test(await d.textContent('#stCount')));
  // a friend's code pasted from Discord, posted with a credit
  const friend = codeFor('Echo', ['HEAD_GEK', 'TORSO_GEK'], [[0.9, 0.8, 0.1, 1]]);
  await d.fill('#stPaste', 'Echo (Dre\'s Clone) ' + friend); await d.click('#stAdd'); await d.waitForSelector('#stView [data-st="post"]');
  await d.click('#stView [data-st="post"]'); await d.waitForSelector('#tgBy');
  await d.fill('#tgBy', '4gotAboutDre'); await d.click('#tgPost'); await d.waitForSelector('#tgNote a');
  const ep = (await (await api('/api/posts?q=echo')).json()).posts[0];
  ok('a friend\'s traveller goes up with the credit', ep && ep.name === 'Echo' && ep.by === '4gotAboutDre' && ep.from === 'drydock');
  await g.goto(SITE + '/gallery.html#t=' + ep.id); await g.waitForSelector(`#t-${ep.id}`);
  ok('…and the gallery card says who shared it', /Shared by 4gotAboutDre/.test(await g.textContent(`#t-${ep.id} .meta`)));
  proc.kill();

  // the front page leads with DryDock, then the in-browser way
  await p.goto(SITE + '/'); await p.waitForSelector('.dd.top');
  ok('the front page puts DryDock first, then "Or do it right here"', await p.evaluate(() => { const dd = document.querySelector('.dd.top'), get = document.querySelector('#getBtn'); return !!(dd.compareDocumentPosition(get) & Node.DOCUMENT_POSITION_FOLLOWING) && /easiest way/i.test(dd.textContent) && /Or do it right here/.test(document.querySelector('.or-here').textContent); }));

  // DryDock's look, light and dark: the switch on every page, remembered across pages
  for (const [pg, url] of [[p, '/'], [g, '/gallery.html']]) { await pg.goto(SITE + url); await pg.waitForSelector('.theme svg'); }
  await p.emulateMedia({ colorScheme: 'light' }); await g.emulateMedia({ colorScheme: 'light' });
  const bgOf = (pg) => pg.evaluate(() => getComputedStyle(document.body).backgroundColor);
  ok('light by default (DryDock\'s icy background)', (await bgOf(p)) === 'rgb(230, 240, 245)' && (await bgOf(g)) === 'rgb(230, 240, 245)');
  await p.screenshot({ path: path.join(out, 'front-light.png'), fullPage: true }); await g.screenshot({ path: path.join(out, 'gallery-light.png') });
  await p.click('.top .theme');
  ok('the switch turns the page dark', (await bgOf(p)) === 'rgb(8, 20, 26)' && /Light mode/.test(await p.getAttribute('.top .theme', 'aria-label')));
  await g.reload(); await g.waitForSelector('.theme svg');
  ok('…and the other pages follow', (await bgOf(g)) === 'rgb(8, 20, 26)');
  await p.screenshot({ path: path.join(out, 'front-dark.png'), fullPage: true }); await g.screenshot({ path: path.join(out, 'gallery-dark.png') });
  await a.goto(SITE + '/admin.html'); await a.fill('#tok', ADMIN); await a.click('#login button[type=submit]'); await a.waitForSelector('#main:not([hidden])'); await a.click('#tabs [data-v="all"]');
  await a.screenshot({ path: path.join(out, 'admin-dark.png') });
  ok('the admin page is themed too', (await bgOf(a)) === 'rgb(8, 20, 26)');
  await p.click('.top .theme');

  // phones
  for (const [pg, url] of [[p, '/'], [g, '/gallery.html'], [a, '/admin.html']]) {
    await pg.setViewportSize({ width: 390, height: 800 }); await pg.goto(SITE + url); await pg.waitForTimeout(400);
    ok('no sideways scroll on a phone: ' + url, await pg.evaluate(() => document.documentElement.scrollWidth <= 391));
  }
  await g.screenshot({ path: path.join(out, 'gallery-phone.png'), fullPage: true });
  await g.setViewportSize({ width: 1280, height: 900 }); await g.goto(SITE + '/gallery.html'); await g.waitForSelector('.card'); await g.screenshot({ path: path.join(out, 'gallery.png') });
  await p.setViewportSize({ width: 1280, height: 900 }); await p.goto(SITE + '/'); await p.screenshot({ path: path.join(out, 'front.png'), fullPage: true });
  ok('no page errors', errs.length === 0); if (errs.length) console.log(errs);
  await b.close(); server.close(); hook.close(); console.log(fails.length ? `\n${fails.length} FAILED` : '\nALL PASS'); process.exit(fails.length ? 1 : 0);
})();
