// GET /api/stats: {made, shared}: travellers made (each look once) and in the gallery.
// POST /api/stats {code}: count a code just made from a save, on the site or by DryDock's Share (only a hash of it is kept).
import { store, json, fail, sha, ipHash, rateOk, readCode, readBody, countMade, readStats } from '../lib/core.mjs';

export default async (req, context) => {
  const s = await store();
  if (req.method === 'POST') {
    let t;
    try { t = readCode((await readBody(req, 64 * 1024)).code); } catch (e) { return fail(e.message); }
    if (await rateOk(s, 'made', ipHash(req, context), 30)) await countMade(s, sha(t.code).slice(0, 12));
  } else if (req.method !== 'GET') return fail('Use GET or POST.', 405);
  return json(await readStats(s));
};
export const config = { path: '/api/stats' };
