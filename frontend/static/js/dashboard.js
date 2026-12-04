(async function () {
  let d;
  try { d = await api('/api/dashboard'); } catch (e) { toast(e.message, true); return; }
  const s = d.stats;
  $('#facts').innerHTML = [
    ['Active examinations', s.open_exams + ' of ' + s.total_exams], ['Students in exam now', s.live_now], ['Registered participants', s.participants],
    ['Suspicious events', s.events], ['Awaiting review', s.pending]].map(([l, v]) => `<div><div class="v">${v}</div><div class="l">${l}</div></div>`).join('');
  const ch = (id, emptyId, labels, vals, horizontal) => {
    if (!vals.length || vals.every(v => v === 0)) { $(id).parentElement.hidden = true; $(emptyId).hidden = false; return; }
    new Chart($(id), {type: 'bar', data: {labels, datasets: [{data: vals, backgroundColor: '#315B78', borderRadius: 2, maxBarThickness: 34}]},
      options: {indexAxis: horizontal ? 'y' : 'x', maintainAspectRatio: false, plugins: {legend: {display: false}}, scales: {[horizontal ? 'x' : 'y']: {beginAtZero: true, ticks: {precision: 0}, grid: {color: '#EEF1F4'}}, [horizontal ? 'y' : 'x']: {grid: {display: false}}}}});
  };
  ch('#chType', '#chTypeEmpty', d.by_type.map(x => x.label), d.by_type.map(x => x.n), true);
  ch('#chExam', '#chExamEmpty', d.by_exam.map(x => x.title), d.by_exam.map(x => x.n), false);
  $('#recent').innerHTML = d.recent.map(e => `<tr class="click" onclick="location.href='/teacher/events?open=${e.id}'"><td class="nowrap">${esc(e.student_name)}<div class="muted small">${esc(e.student_no)}</div></td><td>${esc(e.exam_title)}</td><td>${esc(e.label)}</td><td class="nowrap">${esc(e.occurred_at)}</td><td>${sevTag(e.severity)}</td><td>${reviewTag(e.review_status)}</td></tr>`).join('')
    || '<tr><td colspan="6" class="empty">No suspicious events yet. They appear here when a student is monitored.</td></tr>';
  const lab = {ready: 'joined', in_progress: 'is taking the exam', submitted: 'submitted', expired: 'timed out'};
  $('#activity').innerHTML = d.activity.map(a => `<li><b>${esc(a.full_name)}</b> ${lab[a.status] || a.status}<div class="muted small">${esc(a.title)}</div><time>${esc(a.at)}</time></li>`).join('') || '<li class="muted">No activity yet.</li>';
})();
