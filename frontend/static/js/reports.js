let chart;
async function load() {
  const q = new URLSearchParams(); if ($('#rx').value) q.set('exam', $('#rx').value); if ($('#rs').checked) q.set('simulated', '1');
  let d; try { d = await api('/api/reports?' + q); } catch (e) { toast(e.message, true); return; }
  const t = d.totals;
  $('#facts').innerHTML = [['Examinations', t.exams], ['Monitored students', t.students], ['Completed sessions', t.sessions], ['Suspicious events', t.events]].map(([l, v]) => `<div><div class="v">${v}</div><div class="l">${l}</div></div>`).join('');
  if (chart) chart.destroy();
  const has = d.by_type.length > 0; $('#chType').parentElement.hidden = !has; $('#chEmpty').hidden = has;
  if (has) chart = new Chart($('#chType'), {type: 'bar', data: {labels: d.by_type.map(x => x.label), datasets: [{data: d.by_type.map(x => x.n), backgroundColor: d.by_type.map(x => ({high: '#C44D4D', medium: '#C18A32', low: '#315B78'}[x.severity])), borderRadius: 2, maxBarThickness: 30}]},
    options: {indexAxis: 'y', maintainAspectRatio: false, plugins: {legend: {display: false}}, scales: {x: {beginAtZero: true, ticks: {precision: 0}, grid: {color: '#EEF1F4'}}, y: {grid: {display: false}}}}});
  $('#byExam').innerHTML = d.by_exam.map(x => `<tr><td><a href="/teacher/exams/${x.id}">${esc(x.title)}</a></td><td class="right">${x.students}</td><td class="right">${x.completed}</td><td class="right">${x.events}</td></tr>`).join('') || '<tr><td colspan="4" class="empty">No examinations.</td></tr>';
  $('#byStudent').innerHTML = d.by_student.map(x => `<tr><td>${esc(x.full_name)}</td><td>${esc(x.student_no)}</td><td>${esc(x.exam_title)}</td><td class="right">${x.n}</td><td class="right">${x.high || 0}</td><td class="nowrap">${esc(x.last_at)}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">No student has any recorded event.</td></tr>';
  $('#sessions').innerHTML = d.sessions.map(s => `<tr><td>${esc(s.full_name)} <span class="muted small">${esc(s.student_no)}</span>${s.source === 'simulated' ? ' <span class="badge sim">Simulated</span>' : ''}</td><td>${esc(s.title)}</td><td><span class="tag ${s.status}">${s.status === 'expired' ? 'Timed out' : 'Submitted'}</span></td><td class="nowrap">${esc(s.ended_at || '-')}</td><td class="right">${s.score ?? '-'} / ${s.total_questions ?? '-'}</td><td class="right">${s.events}</td><td class="right"><a class="btn sm" href="/teacher/sessions/${s.id}/report">Open report</a></td></tr>`).join('') || '<tr><td colspan="7" class="empty">No completed sessions yet.</td></tr>';
}
$('#rx').onchange = $('#rs').onchange = load; load();
