const exId = $('.facts').dataset.exam;
$('#toggle').onclick = async () => { try { await api(`/api/exams/${exId}/status`, {json: {status: $('#toggle').dataset.status === 'open' ? 'closed' : 'open'}}); location.reload(); } catch (e) { toast(e.message, true); } };
$('#regen').onclick = async () => { if (!confirm('Create a new access code? The old code stops working.')) return; try { const r = await api(`/api/exams/${exId}/code`, {json: {}}); $('#codeVal').textContent = r.access_code; toast('New access code created'); } catch (e) { toast(e.message, true); } };
$('#qForm').addEventListener('submit', async e => {
  e.preventDefault(); $('#qErr').textContent = '';
  try { await api(`/api/exams/${exId}/questions`, {json: {text: $('#qt').value, a: $('#qa').value, b: $('#qb').value, c: $('#qc').value, d: $('#qd').value, correct: $('#qk').value}}); location.reload(); }
  catch (er) { $('#qErr').textContent = er.message; }
});
$$('[data-del]').forEach(b => b.onclick = async () => { if (!confirm('Delete this question?')) return; try { await api('/api/questions/' + b.dataset.del, {method: 'DELETE'}); location.reload(); } catch (e) { toast(e.message, true); } });
