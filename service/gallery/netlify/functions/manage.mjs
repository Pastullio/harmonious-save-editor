// The poster's private manage link (owner 2026-12-06: "how would HE do that and no one else?"): manage.html#t=<id>&k=<key>.
// The key is the one the gallery gave back when the traveller was posted (kept only as a hash), or a new one the owner
// made on the admin page (which cancels the old one). GET /api/manage?id&key: what can be changed.
// POST {id, key, action: 'save', name?, by?} | {id, key, action: 'picture', picture, ok} | {id, key, action: 'remove'}.
import { store, json, fail, sha, sameSecret, ipHash, rateOk, readPicture, putInIndex, dropFromIndex, readBody, cleanBy, notify, md } from '../lib/core.mjs';

const mine = (p, key) => p && p.keyHash && sameSecret(sha(String(key || '')), p.keyHash);
const view = (p) => ({ id: p.id, name: p.name, by: p.by || '', parts: p.parts, colours: p.colours, from: p.from, created: p.created, picture: p.pic || '', hidden: !!p.hidden });
export default async (req, context) => {
  const s = await store();
  if (req.method === 'GET') {
    const u = new URL(req.url), id = u.searchParams.get('id') || '';
    const p = /^[0-9a-f]{12}$/.test(id) && await s.get('posts/' + id, { type: 'json' });
    if (!p) return fail('This traveller isn\'t in the gallery any more.', 404);
    if (!mine(p, u.searchParams.get('key'))) return fail('This manage link isn\'t valid any more. Ask the gallery\'s owner for a new one.', 403);
    return json(view(p));
  }
  if (req.method !== 'POST') return fail('Use GET or POST.', 405);
  let body; try { body = await readBody(req); } catch (e) { return fail(e.message); }
  const id = String(body.id || '');
  const p = /^[0-9a-f]{12}$/.test(id) && await s.get('posts/' + id, { type: 'json' });
  if (!p) return fail('This traveller isn\'t in the gallery any more.', 404);
  if (!mine(p, body.key)) return fail('This manage link isn\'t valid any more. Ask the gallery\'s owner for a new one.', 403);
  if (!(await rateOk(s, 'manage', ipHash(req, context), 30))) return fail('That\'s a lot of changes in one hour. Try again later.', 429);
  if (body.action === 'remove') {
    await s.delete('posts/' + id); await s.delete('img/' + id); await dropFromIndex(s, id);
    return json({ ok: true, removed: true });
  }
  if (body.action === 'save') {
    if (typeof body.name === 'string') p.name = cleanBy(body.name) || p.name;
    if (typeof body.by === 'string') p.by = cleanBy(body.by);
  } else if (body.action === 'picture') {
    let pic; try { pic = readPicture(body.picture); } catch (e) { return fail(e.message); }
    if (!pic) return fail('Choose a picture first.');
    if (body.ok !== true) return fail('Tick the box to say the picture is yours to share.');
    await s.set('img/' + id, pic.buf, { metadata: { type: pic.type } });
    p.pic = 'waiting'; p.picV = (p.picV || 1) + 1;   // a new picture always waits for the owner's check
    await notify(req, `🖼️ A new picture for **${md(p.name)}** is waiting for your approval (changed with its manage link).`, pic);
  } else return fail('Unknown change.');
  await s.setJSON('posts/' + id, p); await putInIndex(s, p);
  return json({ ok: true, post: view(p) });
};
export const config = { path: '/api/manage' };
