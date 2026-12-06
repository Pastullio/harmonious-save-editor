// GET /api/posts?q=&from=&n=: the gallery, newest first, hidden posts left out. n is how many (48 a page), from the offset.
import { store, json, readIndex } from '../lib/core.mjs';

const pub = ({ hidden, picState, reports, ...p }) => p;
export default async (req) => {
  const u = new URL(req.url), q = (u.searchParams.get('q') || '').trim().toLowerCase().slice(0, 40);
  const from = Math.max(0, parseInt(u.searchParams.get('from'), 10) || 0), n = Math.min(96, Math.max(1, parseInt(u.searchParams.get('n'), 10) || 48));
  const all = (await readIndex(await store())).filter((p) => !p.hidden && (!q || p.name.toLowerCase().includes(q)));
  return json({ total: all.length, posts: all.slice(from, from + n).map(pub), next: from + n < all.length ? from + n : null });
};
export const config = { path: '/api/posts' };
