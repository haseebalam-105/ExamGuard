$('#newExam').addEventListener('submit', async e => {
  e.preventDefault(); $('#newErr').textContent = '';
  try {
    const r = await api('/api/exams', {json: {title: $('#t').value, duration_minutes: $('#d').value, instructions: $('#i').value}});
    location.href = '/teacher/exams/' + r.id;
  } catch (er) { $('#newErr').textContent = er.message; }
});
