// GET /api/img?id=: a post's picture, once it is approved (or straight away when pictures aren't held)
import { store, fail } from '../lib/core.mjs';

export default async (req) => {
  const id = new URL(req.url).searchParams.get('id') || '';
  if (!/^[0-9a-f]{12}$/.test(id)) return fail('No such picture.', 404);
  const s = await store(), p = await s.get('posts/' + id, { type: 'json' });
  if (!p || p.hidden || p.pic !== 'ok') return fail('No such picture.', 404);
  const r = await s.getWithMetadata('img/' + id, { type: 'arrayBuffer' });
  if (!r) return fail('No such picture.', 404);
  return new Response(r.data, { headers: { 'content-type': (r.metadata && r.metadata.type) || 'image/webp', 'cache-control': 'public, max-age=86400', 'x-content-type-options': 'nosniff' } });
};
export const config = { path: '/api/img' };
