// The owner's page (/admin.html) talks to this with "Authorization: Bearer <ADMIN_TOKEN>".
// GET /api/admin: every post with its reports and picture state. GET /api/admin?img=<id>: any picture, approved or not.
// POST /api/admin {action, id}: approve (the picture shows), unpicture (the picture goes), hide, show (also clears reports),
// clear (reports only), delete, newkey (a new manage link, returned as key); {action: 'rebuild'} rebuilds the index from the posts.
import { store, json, fail, env, sameSecret, putInIndex, dropFromIndex, readBody, holdPictures, reportsToHide, sha, newKey } from '../lib/core.mjs';

export default async (req) => {
  const token = env('ADMIN_TOKEN');
  if (!token || token.length < 16) return fail('The admin page isn\'t set up: add ADMIN_TOKEN (16 characters or more) in Netlify.', 503);
  if (!sameSecret((req.headers.get('authorization') || '').replace(/^Bearer\s+/i, ''), token)) return fail('Wrong admin key.', 401);
  const s = await store(), u = new URL(req.url);
  if (req.method === 'GET') {
    const img = u.searchParams.get('img');
    if (img) {
      if (!/^[0-9a-f]{12}$/.test(img)) return fail('No such picture.', 404);
      const r = await s.getWithMetadata('img/' + img, { type: 'arrayBuffer' });
      return r ? new Response(r.data, { headers: { 'content-type': (r.metadata && r.metadata.type) || 'image/webp', 'cache-control': 'no-store', 'x-content-type-options': 'nosniff' } }) : fail('No such picture.', 404);
    }
    const { blobs } = await s.list({ prefix: 'posts/' });
    const posts = [];
    for (const b of blobs) { const p = await s.get(b.key, { type: 'json' }); if (p) { const { keyHash, ...rest } = p; posts.push({ ...rest, reports: (p.reports || []).map(({ who, ...r }) => r), reporters: (p.reports || []).length }); } }
    posts.sort((a, b) => b.created - a.created);
    return json({ posts, settings: { holdPictures: holdPictures(), reportsToHide: reportsToHide() } });
  }
  if (req.method !== 'POST') return fail('Use GET or POST.', 405);
  let body; try { body = await readBody(req, 5000); } catch (e) { return fail(e.message); }
  if (body.action === 'rebuild') {
    const { blobs } = await s.list({ prefix: 'posts/' }); await s.setJSON('index', []);
    for (const b of blobs) { const p = await s.get(b.key, { type: 'json' }); if (p) await putInIndex(s, p); }
    return json({ ok: true, count: blobs.length });
  }
  const id = String(body.id || '');
  const p = /^[0-9a-f]{12}$/.test(id) && await s.get('posts/' + id, { type: 'json' });
  if (!p) return fail('No such traveller.', 404);
  switch (body.action) {
    case 'approve': if (p.pic) p.pic = 'ok'; break;
    case 'unpicture': p.pic = ''; await s.delete('img/' + id); break;
    case 'hide': p.hidden = true; break;
    case 'show': p.hidden = false; p.reports = []; p.cleared = true; break;
    case 'clear': p.reports = []; break;
    case 'newkey': {   // a manage link to hand to the traveller's maker; the old one stops working
      const key = newKey(); p.keyHash = sha(key);
      await s.setJSON('posts/' + id, p);
      return json({ ok: true, key });
    }
    case 'delete': await s.delete('posts/' + id); await s.delete('img/' + id); await dropFromIndex(s, id); return json({ ok: true });
    default: return fail('Unknown action.');
  }
  await s.setJSON('posts/' + id, p); await putInIndex(s, p);
  return json({ ok: true });
};
export const config = { path: '/api/admin' };
