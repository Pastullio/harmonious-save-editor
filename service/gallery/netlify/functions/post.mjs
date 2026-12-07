// POST /api/post {code, picture?, ok?, from?, by?, name?} (name: the card's own, else the code's): put a traveller in the gallery. Answers {id, key, picture} (key lets the
// poster remove it later), or {id, already: true} when that exact look is in the gallery already.
import { store, json, fail, sha, newKey, ipHash, rateOk, readCode, readPicture, holdPictures, putInIndex, readBody, notify, md, cleanBy, countMade } from '../lib/core.mjs';

export default async (req, context) => {
  if (req.method !== 'POST') return fail('Use POST.', 405);
  let body, t, pic;
  try { body = await readBody(req); t = readCode(body.code); pic = readPicture(body.picture); } catch (e) { return fail(e.message); }
  if (pic && body.ok !== true) return fail('Tick the box to say the picture is yours to share.');
  const s = await store(), id = sha(t.code).slice(0, 12);
  const had = await s.get('posts/' + id, { type: 'json' });
  if (had) {
    // the same look again with a picture, on a card that has none (a colour card posted on the website, then DryDock):
    // the picture is added. Codes are public, so anyone could try this: such a picture always waits for the owner's check.
    if (pic && !had.pic && !had.hidden) {
      if (!(await rateOk(s, 'post', ipHash(req, context), 6))) return fail('That\'s a lot of travellers in one hour. Try again later.', 429);
      await s.set('img/' + id, pic.buf, { metadata: { type: pic.type } });
      had.pic = 'waiting'; had.picV = (had.picV || 1) + 1; if (had.from !== 'drydock' && body.from === 'drydock') had.from = 'drydock';
      await s.setJSON('posts/' + id, had); await putInIndex(s, had);
      await notify(req, `🖼️ A picture for **${md(had.name)}** is waiting for your approval (added ${had.from === 'drydock' ? 'from DryDock' : 'on the website'}).`, pic);
      return json({ id, already: true, added: true, picture: 'waiting' });
    }
    return json({ id, already: true, hidden: !!had.hidden });
  }
  const who = ipHash(req, context);
  if (!(await rateOk(s, 'post', who, 6))) return fail('That\'s a lot of travellers in one hour. Try again later.', 429);
  const key = newKey();
  const p = { ...t, id, name: (typeof body.name === 'string' && cleanBy(body.name)) || t.name, by: cleanBy(body.by), from: body.from === 'drydock' ? 'drydock' : 'web', created: Date.now(), pic: pic ? (holdPictures() ? 'waiting' : 'ok') : '', picV: 1, hidden: false, reports: [], keyHash: sha(key), who };
  if (pic) await s.set('img/' + id, pic.buf, { metadata: { type: pic.type } });
  await s.setJSON('posts/' + id, p);
  await putInIndex(s, p);
  await countMade(s, id);
  if (p.pic === 'waiting') await notify(req, `🖼️ **${md(p.name)}**${p.by ? ` (shared by ${md(p.by)})` : ''} was posted ${p.from === 'drydock' ? 'from DryDock' : 'on the website'} with a picture waiting for your approval.`, pic);
  return json({ id, key, picture: p.pic });
};
export const config = { path: '/api/post' };
