// POST /api/remove {id, key}: the poster takes their own traveller out (the key came back when they posted)
import { store, json, fail, sha, sameSecret, dropFromIndex, readBody } from '../lib/core.mjs';

export default async (req) => {
  if (req.method !== 'POST') return fail('Use POST.', 405);
  let body; try { body = await readBody(req, 5000); } catch (e) { return fail(e.message); }
  const id = String(body.id || '');
  if (!/^[0-9a-f]{12}$/.test(id)) return fail('No such traveller.', 404);
  const s = await store(), p = await s.get('posts/' + id, { type: 'json' });
  if (!p) return json({ ok: true });
  if (!sameSecret(sha(String(body.key || '')), p.keyHash)) return fail('Only the person who posted this traveller can remove it.', 403);
  await s.delete('posts/' + id); await s.delete('img/' + id); await dropFromIndex(s, id);
  return json({ ok: true });
};
export const config = { path: '/api/remove' };
