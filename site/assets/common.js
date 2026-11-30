// Shared helpers for the screener and the guide. Plain ES module, no build step.
export const $ = s => document.querySelector(s);
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
export const store = {
  get(k, d) { try { const v = localStorage.getItem('mfs.' + k); return v ? JSON.parse(v) : d } catch (e) { return d } },
  set(k, v) { try { localStorage.setItem('mfs.' + k, JSON.stringify(v)) } catch (e) { } }
};
const FIELD = { category: 'cat', index_name: 'ix', asset_class: 'ac', structure: 'st' };
export const subField = k => FIELD[k] || k;

export async function loadData() {
  const [l, r] = await Promise.all([fetch('data/latest.json', { cache: 'no-cache' }), fetch('data/rules.json', { cache: 'no-cache' })]);
  if (!l.ok || !r.ok) throw new Error('Data files not found');
  const latest = await l.json(), rules = await r.json();
  const funds = latest.rows.map(row => { const o = {}; latest.keys.forEach((k, i) => o[k] = row[i]); return o });
  return { latest, rules, funds, M: rules.measures };
}
export async function loadHealth() { try { const r = await fetch('data/health.json', { cache: 'no-cache' }); return r.ok ? r.json() : null } catch (e) { return null } }

export function fmt(M, k, v) {
  if (v == null || Number.isNaN(v)) return '–';
  const f = (M[k] || {}).format || 'ratio';
  if (f === 'crore') return '₹' + Math.round(v).toLocaleString('en-IN') + ' Cr';
  if (f === 'years') { const y = +v.toFixed(1); return y + (y === 1 ? ' yr' : ' yrs') }
  if (f === 'pct') return v.toFixed(2) + '%';
  if (f === 'pct0') return Math.round(v) + '%';
  if (f === 'pct3') return v.toFixed(3) + '%';
  if (f === 'num') return v.toLocaleString('en-IN', { maximumFractionDigits: 2 });
  if (f === 'text') return String(v);
  return v.toFixed(2);
}
export const better = (M, k) => (M[k] || {}).better || 'high';
export const unit = (M, k) => ({ crore: '₹ Cr', years: 'yrs', pct: '%', pct0: '%', pct3: '%' }[(M[k] || {}).format] || '');

// Derived measures depend on the risk-free rate the user can edit.
export function val(f, k, rf) {
  if (k === 'alpha') return (f.c3 != null && f.b3 != null && f.beta != null && f.bn && !f.bn.includes('beta only')) ? f.c3 - (rf + f.beta * (f.b3 - rf)) : null;
  if (k === 'sharpe') return (f.c3 != null && f.vol) ? (f.c3 - rf) / f.vol : null;
  if (k === 'sortino') return (f.c3 != null && f.dd) ? (f.c3 - rf) / f.dd : null;
  return f[k] ?? null;
}

// Apply one fund type's checks (with the user's edited limits) and score the survivors 0-100.
export function screen(ft, funds, M, rf, checks) {
  for (const f of funds) {
    f._fail = []; f._unk = []; f._s = null;
    for (const c of checks) {
      if (!c.on || Number.isNaN(c.value)) continue;
      const v = val(f, c.measure, rf), lbl = (M[c.measure] || {}).label || c.measure;
      if (v == null) { c.missing === 'pass' ? f._unk.push(lbl) : f._fail.push(lbl + ' (no data)'); continue }
      if (c.op === '>=' ? v < c.value : v > c.value) f._fail.push(lbl);
    }
  }
  const pass = funds.filter(f => !f._fail.length);
  const parts = new Map(pass.map(f => [f, []]));
  for (const rk of ft.rank_by) {
    const k = rk.measure, low = better(M, k) === 'low';
    const xs = pass.map(f => [val(f, k, rf), f]).filter(x => x[0] != null);
    if (xs.length < 2) continue;
    const sorted = xs.map(x => x[0]).sort((a, b) => a - b);
    for (const [v, f] of xs) { const p = sorted.indexOf(v) / (sorted.length - 1); parts.get(f).push(low ? 1 - p : p) }
    // a fund with no data for a ranking measure gets the middle score for it, so "unknown" never looks best
    for (const f of pass) if (val(f, k, rf) == null) parts.get(f).push(0.5);
  }
  for (const f of pass) { const p = parts.get(f); f._s = p.length ? Math.round(100 * p.reduce((a, b) => a + b, 0) / p.length) : 0 }
  pass.sort((a, b) => b._s - a._s || (b.aum || 0) - (a.aum || 0));
  return pass;
}

export function quantiles(xs) {
  const v = xs.filter(x => x != null && !Number.isNaN(x)).sort((a, b) => a - b);
  if (v.length < 3) return null;
  const q = p => { const i = (v.length - 1) * p, lo = Math.floor(i), hi = Math.ceil(i); return v[lo] + (v[hi] - v[lo]) * (i - lo) };
  return [q(.1), q(.25), q(.5), q(.75), q(.9), v.length];
}

export function freshness(latest) {
  const d = latest.nav_date ? new Date(latest.nav_date + 'T00:00:00') : null;
  const gen = latest.generated_at ? new Date(latest.generated_at) : null;
  const opts = { day: 'numeric', month: 'short', year: 'numeric' };
  return { nav: d ? d.toLocaleDateString('en-GB', opts) : 'unknown', updated: gen ? gen.toLocaleString('en-GB', { ...opts, hour: '2-digit', minute: '2-digit' }) : 'unknown',
    days: d ? Math.round((Date.now() - d.getTime()) / 864e5) : null };
}
