$$('[data-run]').forEach(b => b.onclick = async () => {
  const cell = $('#r-' + b.dataset.run); b.disabled = true; cell.textContent = 'Processing frames...';
  try {
    const r = await api('/api/testlab/run', {json: {scenario: b.dataset.run, exam_id: $('#exam').value}});
    cell.innerHTML = `${r.frames} frames analysed. ` + (r.events.length ? r.events.map(e => `<span class="tag ${e.severity}">${esc(e.label)}</span>`).join(' ') : 'No events detected.') + ` <a href="/teacher/sessions/${r.session_id}/report">Session report</a>`;
  } catch (e) { cell.textContent = e.message; toast(e.message, true); }
  b.disabled = false;
});
$('#clear').onclick = async () => { if (!confirm('Delete all simulated sessions, events and their evidence images?')) return; const r = await api('/api/testlab/clear', {json: {}}); toast(r.removed + ' simulated sessions removed'); $$('[id^=r-]').forEach(c => c.textContent = 'Not run'); };
