// The traveller gallery's shared pieces (owner 2026-12-06): storage, reading a share code, rate limits, the public index.
// Storage is Netlify Blobs (store "travellers"): posts/<id> (the whole post, private fields too), img/<id> (the picture),
// index (every post's public fields, newest first, so the gallery is one read), rate/<what>/<ip hash>.
// Tests put a stand-in store on globalThis.__HDT_STORE.
import { createHash, timingSafeEqual, randomBytes } from 'node:crypto';
import { inflateRawSync } from 'node:zlib';

export const env = (k, d = '') => (globalThis.Netlify && globalThis.Netlify.env ? globalThis.Netlify.env.get(k) : process.env[k]) ?? d;
export async function store() {
  if (globalThis.__HDT_STORE) return globalThis.__HDT_STORE;
  const { getStore } = await import('@netlify/blobs');
  return getStore({ name: 'travellers', consistency: 'strong' });
}

export const json = (body, status = 200, extra = {}) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store', ...extra } });
export const fail = (msg, status = 400) => json({ error: msg }, status);
export const sha = (s) => createHash('sha256').update(s).digest('hex');
export const newKey = () => randomBytes(18).toString('base64url');
export function sameSecret(a, b) {
  const x = Buffer.from(String(a || '')), y = Buffer.from(String(b || ''));
  return x.length === y.length && x.length > 0 && timingSafeEqual(x, y);
}
// who is asking, as a salted hash (the address itself is never kept)
export function ipHash(req, context) {
  const ip = (context && context.ip) || req.headers.get('x-nf-client-connection-ip') || req.headers.get('x-forwarded-for') || 'unknown';
  return sha(env('IP_SALT', 'harmonious-travellers') + '|' + String(ip).split(',')[0].trim()).slice(0, 24);
}
// at most `max` of `what` per hour from one address
export async function rateOk(s, what, who, max) {
  const key = `rate/${what}/${who}`, now = Date.now();
  const seen = ((await s.get(key, { type: 'json' })) || []).filter((t) => now - t < 3600e3);
  if (seen.length >= max) return false;
  seen.push(now); await s.setJSON(key, seen);
  return true;
}

// A share code as DryDock's travCodeRead reads it (same rules), plus a summary for the gallery card.
const WORD = /^[\w^ .-]{1,64}$/;
export function readCode(text) {
  const m = /HDT(\d+):([A-Za-z0-9+/]{8,40000})/.exec(String(text || ''));
  if (!m) throw new Error('That isn\'t a traveller share code (they start with HDT1:).');
  if (+m[1] !== 1) throw new Error('This code was made by a newer DryDock than the gallery knows.');
  let doc;
  try {
    const raw = inflateRawSync(Buffer.from(m[2], 'base64'), { maxOutputLength: 200000 });
    doc = JSON.parse(raw.toString('utf8'));
  } catch (_) { throw new Error('This code is cut off or damaged. Copy the whole code again.'); }
  const word = (x) => typeof x === 'string' && WORD.test(x), bad = new Error('This code isn\'t a traveller the gallery can read.');
  if (!doc || !Array.isArray(doc.g) || !doc.g.length || doc.g.length > 80 || !doc.g.every(word)) throw bad;
  const colours = [];
  for (const x of Array.isArray(doc.c) ? doc.c.slice(0, 200) : []) {
    if (!Array.isArray(x) || !word(x[0]) || typeof x[1] !== 'string' || !(x[1] === '' || word(x[1]))) throw bad;
    const c = x.slice(2, 5).map(Number); if (c.length < 3 || c.some((v) => !isFinite(v))) throw bad;
    const h = '#' + c.map((v) => Math.round(Math.max(0, Math.min(1, v)) * 255).toString(16).padStart(2, '0')).join('');
    if (!colours.includes(h)) colours.push(h);
  }
  const finishes = Array.isArray(doc.t) ? doc.t.length : 0;
  if (Array.isArray(doc.t) && !doc.t.slice(0, 200).every((x) => Array.isArray(x) && word(x[0]) && word(x[1]))) throw bad;
  const name = String(doc.n || '').replace(/<[^>]*>/g, '').replace(/[<>\\/:*?"|\x00-\x1f​-‏‪-‮]/g, '').trim().slice(0, 40) || 'Traveller';
  return { code: m[0], name, parts: doc.g.length, colours: colours.slice(0, 16), finishes };
}

// a picture as sent (base64, maybe a data: URL): JPEG, PNG or WebP, at most 1.5 MB
export function readPicture(b64) {
  if (!b64) return null;
  const buf = Buffer.from(String(b64).replace(/^data:[\w/+.-]+;base64,/, ''), 'base64');
  if (buf.length < 64) throw new Error('That picture is empty.');
  if (buf.length > 1.5 * 1024 * 1024) throw new Error('That picture is too big (1.5 MB at most).');
  const type = buf[0] === 0xff && buf[1] === 0xd8 ? 'image/jpeg'
    : buf.subarray(0, 8).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])) ? 'image/png'
      : buf.subarray(0, 4).toString('latin1') === 'RIFF' && buf.subarray(8, 12).toString('latin1') === 'WEBP' ? 'image/webp' : '';
  if (!type) throw new Error('Pictures must be JPEG, PNG or WebP.');
  return { buf, type };
}

// who shared someone else's traveller (optional), cleaned like a name
export const cleanBy = (t) => String(t || '').replace(/<[^>]*>/g, '').replace(/[<>\\/:*?"|\x00-\x1f\u200b-\u200f\u202a-\u202e]/g, '').trim().slice(0, 40);
// what anyone may see of a post
export const publicOf = (p) => ({ id: p.id, name: p.name, code: p.code, parts: p.parts, colours: p.colours, finishes: p.finishes, from: p.from, by: p.by || '', created: p.created, pic: p.pic === 'ok' ? p.picV || 1 : 0, waiting: p.pic === 'waiting' });
export const listed = (p) => !p.hidden;
export const holdPictures = () => !/^(0|no|off|false)$/i.test(env('HOLD_PICTURES', '1'));
export const reportsToHide = () => Math.max(1, parseInt(env('REPORTS_TO_HIDE', '3'), 10) || 3);

// the index: every post's summary (public fields + moderation state), newest first
export async function readIndex(s) { return (await s.get('index', { type: 'json' })) || []; }
export async function putInIndex(s, p) {
  const idx = (await readIndex(s)).filter((x) => x.id !== p.id);
  idx.unshift({ ...publicOf(p), hidden: !!p.hidden, picState: p.pic || '', reports: (p.reports || []).length });
  idx.sort((a, b) => b.created - a.created);
  await s.setJSON('index', idx);
}
export async function dropFromIndex(s, id) { await s.setJSON('index', (await readIndex(s)).filter((x) => x.id !== id)); }
export async function readBody(req, max = 2.5 * 1024 * 1024) {
  const t = await req.text();
  if (t.length > max) throw new Error('Too much was sent.');
  try { return JSON.parse(t || '{}'); } catch (_) { throw new Error('That request wasn\'t readable.'); }
}

// a name as plain text in a Discord message
export const md = (t) => String(t).replace(/[\\_*~`|>\[\]()#-]/g, '\\$&');
// Tell the owner something needs a look: a message to a Discord channel of theirs (NOTIFY_DISCORD_WEBHOOK, a webhook URL
// from Server Settings > Integrations > Webhooks), with the picture attached when there is one. Never holds up or fails
// the request it came from: 4 seconds at most, errors ignored.
export async function notify(req, text, pic) {
  const hook = env('NOTIFY_DISCORD_WEBHOOK');
  if (!/^https:\/\/(discord\.com|discordapp\.com|canary\.discord\.com)\/api\/webhooks\//.test(hook) && !env('NOTIFY_TEST_HOOK')) return false;
  const url = env('NOTIFY_TEST_HOOK') || hook, site = new URL(req.url).origin;
  const payload = { username: 'Traveller gallery', content: text.replace(/@/g, '@\u200b') + `\nReview: ${site}/admin.html`, allowed_mentions: { parse: [] } };
  const ext = pic ? { 'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp' }[pic.type] : '';
  const form = new FormData();
  if (pic) { payload.embeds = [{ image: { url: 'attachment://picture.' + ext } }]; form.append('files[0]', new Blob([pic.buf], { type: pic.type }), 'picture.' + ext); }
  form.append('payload_json', JSON.stringify(payload));
  try {
    const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), 4000);
    const r = await fetch(url, { method: 'POST', body: form, signal: ctl.signal }); clearTimeout(t);
    return r.ok;
  } catch (_) { return false; }
}

// The counter (owner 2026-12-06: "a counter that shows how many characters have been created"): each look counts once,
// kept as made/<id> (an empty marker; the id is a hash of the code, nothing about the person), the total in `stats`.
export async function countMade(s, id) {
  if (await s.get('made/' + id)) return false;
  await s.set('made/' + id, '1');
  const st = (await s.get('stats', { type: 'json' })) || { made: 0 };
  st.made = (st.made || 0) + 1;
  await s.setJSON('stats', st);
  return true;
}
// Travellers made before DryDock's share codes were counted (owner 2026-12-08: 13 known, the site had counted 5).
// MADE_EARLIER in the site's settings overrides it.
const madeEarlier = () => { const n = Number(process.env.MADE_EARLIER); return Number.isFinite(n) && n >= 0 ? n : 8; };
export async function readStats(s) {
  const st = (await s.get('stats', { type: 'json' })) || { made: 0 }, shared = (await readIndex(s)).filter(listed).length;
  return { made: Math.max(st.made || 0, shared) + madeEarlier(), shared };
}
