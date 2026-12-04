let current = null, list = [];
const ids = {exam: 'fx', student: 'fs', type: 'ft', severity: 'fv', review: 'fr', from: 'ff', to: 'fe', source: 'fo'};
function query() { const q = new URLSearchParams(); for (const [k, id] of Object.entries(ids)) { const v = $('#' + id).value.trim(); if (v) q.set(k, v); } return q; }
async function load() {
  try { list = (await api('/api/events?' + query())).events; } catch (e) { toast(e.message, true); return; }
  $('#rows').innerHTML = list.map(e => `<tr class="click" data-id="${e.id}"><td>${esc(e.student_name)}${simBadge(e)}</td><td>${esc(e.student_no)}</td><td>${esc(e.exam_title)}</td><td>${esc(e.label)}</td><td class="nowrap">${esc(e.occurred_at)}</td><td>${sevTag(e.severity)}</td><td>${e.evidence_id ? `<a href="#" data-id="${e.id}">View screenshot</a>` : '<span class="muted">None</span>'}</td><td>${reviewTag(e.review_status)}</td></tr>`).join('')
    || '<tr><td colspan="8" class="empty">No events match these filters.</td></tr>';
  $('#count').textContent = `${list.length} event${list.length === 1 ? '' : 's'} shown`;
  $('#csv').href = '/api/reports/export.csv?' + query();
}
function open_(id) {
  current = list.find(e => e.id == id); if (!current) return;
  const e = current;
  $('#mt').textContent = e.label;
  $('#mbody').innerHTML = `<div class="grid2" style="grid-template-columns:1.3fr 1fr"><div id="evbox"></div><div><dl class="kv"><dt>Student</dt><dd>${esc(e.student_name)} (${esc(e.student_no)})</dd><dt>Examination</dt><dd>${esc(e.exam_title)}</dd><dt>Time</dt><dd>${esc(e.occurred_at)}</dd><dt>Severity</dt><dd>${sevTag(e.severity)}</dd><dt>Review</dt><dd>${reviewTag(e.review_status)}</dd><dt>Source</dt><dd>${e.source === 'simulated' ? 'Simulated test' : 'Webcam'}</dd><dt>Detail</dt><dd>${esc(e.detail)}</dd><dt>Measurements</dt><dd class="small">Faces: ${e.metrics.face_count}; position: ${esc(e.metrics.pose)}; motion: ${e.metrics.motion_pct}%; brightness: ${e.metrics.brightness}</dd></dl>
  <div class="field" style="margin-top:14px"><label for="note">Review note</label><textarea id="note" maxlength="500">${esc(e.review_note || '')}</textarea></div>
  <p class="hint">Automatic flag. It requires review and is not proof of misconduct.</p></div></div>`;
  $('#evbox').appendChild(evidenceImg(e));
  $('#modal').classList.add('open'); $('#mclose').focus();
}
const close_ = () => $('#modal').classList.remove('open');
$('#rows').addEventListener('click', ev => { ev.preventDefault(); const tr = ev.target.closest('tr[data-id]'); if (tr) open_(tr.dataset.id); });
$('#mclose').onclick = close_; $('#modal').addEventListener('click', e => { if (e.target.id === 'modal') close_(); }); document.addEventListener('keydown', e => { if (e.key === 'Escape') close_(); });
$$('[data-rv]').forEach(b => b.onclick = async () => {
  try { await api(`/api/events/${current.id}/review`, {json: {status: b.dataset.rv, note: $('#note').value}}); toast('Review saved'); close_(); await load(); } catch (e) { toast(e.message, true); }
});
$$('#filters select,#filters input').forEach(el => el.addEventListener(el.tagName === 'INPUT' && el.type === 'text' ? 'input' : 'change', load));
load().then(() => { const o = new URLSearchParams(location.search).get('open'); if (o) { $('#fo').value = 'all'; load().then(() => open_(o)); } });
