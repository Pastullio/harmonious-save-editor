// POST /api/report {id, reason, note?}: flag a post. Enough reports (REPORTS_TO_HIDE, default 3) hide it until the owner looks.
import { store, json, fail, ipHash, rateOk, reportsToHide, putInIndex, readBody, notify, md } from '../lib/core.mjs';

const REASONS = ['picture', 'name', 'spam', 'other'];
export default async (req, context) => {
  if (req.method !== 'POST') return fail('Use POST.', 405);
  let body; try { body = await readBody(req, 20000); } catch (e) { return fail(e.message); }
  const id = String(body.id || ''), reason = REASONS.includes(body.reason) ? body.reason : 'other';
  if (!/^[0-9a-f]{12}$/.test(id)) return fail('No such traveller.', 404);
  const s = await store(), p = await s.get('posts/' + id, { type: 'json' });
  if (!p) return fail('No such traveller.', 404);
  const who = ipHash(req, context);
  if (!(await rateOk(s, 'report', who, 20))) return fail('Too many reports from here in one hour.', 429);
  p.reports = (p.reports || []).filter((r) => r.who !== who);   // one report per person per post
  p.reports.push({ at: Date.now(), reason, note: String(body.note || '').replace(/[\x00-\x1f]/g, ' ').slice(0, 300), who });
  const wasHidden = p.hidden;
  if (p.reports.length >= reportsToHide() && !p.cleared) p.hidden = true;
  await s.setJSON('posts/' + id, p); await putInIndex(s, p);
  if (p.hidden && !wasHidden) await notify(req, `🚩 **${md(p.name)}** was reported ${p.reports.length} times and is hidden until you look.`);
  return json({ ok: true });
};
export const config = { path: '/api/report' };
