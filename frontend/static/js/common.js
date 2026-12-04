const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function api(url, opts = {}) {
  const o = {headers: {}, ...opts};
  if (opts.json !== undefined) { o.method = o.method || 'POST'; o.headers['Content-Type'] = 'application/json'; o.body = JSON.stringify(opts.json); }
  let r;
  try { r = await fetch(url, o); } catch (e) { throw new Error('Cannot reach the ExamGuard server. Check the connection.'); }
  if (r.status === 401 && url.startsWith('/api/') && !url.startsWith('/api/student')) { location.href = '/teacher/login'; throw new Error('Signed out'); }
  let d = null; try { d = await r.json(); } catch (e) {}
  if (!r.ok) { const err = new Error((d && d.error) || `Request failed (${r.status})`); err.status = r.status; throw err; }
  return d;
}
let _tt;
function toast(msg, bad) { const t = $('#toast'); if (!t) return; t.textContent = msg; t.className = 'toast' + (bad ? ' err' : ''); t.style.display = 'block'; clearTimeout(_tt); _tt = setTimeout(() => t.style.display = 'none', 3500); }
const sevTag = s => `<span class="tag ${s}">${s[0].toUpperCase() + s.slice(1)}</span>`;
const reviewLabel = {pending: 'Pending review', cleared: 'Cleared', flagged: 'Flagged'};
const reviewTag = s => `<span class="tag ${s}">${reviewLabel[s] || s}</span>`;
const simBadge = e => e.source === 'simulated' ? ' <span class="badge sim">Simulated</span>' : '';
const fmtTime = s => { const m = Math.floor(s / 60), x = s % 60; return String(m).padStart(2, '0') + ':' + String(x).padStart(2, '0'); };
function evidenceImg(ev, kind = 'annotated') {
  const box = document.createElement('div');
  if (!ev.evidence_id) { box.innerHTML = '<div class="missing">No evidence screenshot was stored for this event.</div>'; return box; }
  const img = new Image(); img.className = 'evidence-img'; img.alt = 'Evidence screenshot for ' + ev.label;
  img.onerror = () => { box.innerHTML = '<div class="missing">The evidence file is missing from disk.</div>'; };
  img.src = `/evidence/${ev.id}/${kind}`; box.appendChild(img); return box;
}
