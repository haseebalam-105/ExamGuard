/* Student exam flow: instructions -> camera setup -> monitored exam -> submitted.
   Webcam frames are captured only after the student clicks "Start examination". */
let state = null, stream = null, capTimer = null, tickTimer = null, inFlight = false, endAt = 0, submitted = false, failCount = 0;
const cap = document.createElement('canvas');
const show = id => ['s1', 's2', 's3', 's4'].forEach(s => $('#' + s).hidden = s !== id);

async function init() {
  try { state = await api('/api/student/state'); } catch (e) {
    if (e.status === 401) { location.href = '/'; return; }
    document.body.innerHTML = `<div class="s-wrap"><div class="s-card"><h1>Cannot load the examination</h1><p>${esc(e.message)}</p><a class="btn" href="/">Back</a></div></div>`; return;
  }
  $('#examTitle').textContent = state.exam.title; $('#who').textContent = `${state.student.name} (${state.student.student_id})`;
  $('#t1').textContent = state.exam.title; $('#dur').textContent = `Time allowed: ${state.exam.duration_minutes} minutes. The timer starts when you press Start examination.`;
  $('#rules').innerHTML = state.exam.instructions.map(l => `<li>${esc(l)}</li>`).join('') || '<li>Follow your teacher\'s instructions.</li>';
  if (state.status === 'submitted' || state.status === 'expired') { show('s4'); $('#ref').textContent = '-'; return; }
  show(state.status === 'in_progress' ? 's2' : 's1');
  if (state.status === 'in_progress') { $('#camErr').textContent = 'You were already in this examination. Allow the camera again to continue. The timer kept running.'; }
}

$('#agree').onchange = e => $('#to2').disabled = !e.target.checked;
$('#to2').onclick = () => show('s2');

function camError(e) {
  const m = {NotAllowedError: 'Camera permission was denied. Allow camera access in the browser address bar, then try again.',
    PermissionDeniedError: 'Camera permission was denied. Allow camera access in the browser address bar, then try again.',
    NotFoundError: 'No camera was found on this device. Connect a webcam and try again.',
    NotReadableError: 'The camera is in use by another application. Close it and try again.',
    OverconstrainedError: 'The camera does not support the requested resolution.'};
  return m[e && e.name] || (e && e.message) || 'The camera could not be started.';
}
$('#allow').onclick = async () => {
  $('#camErr').textContent = '';
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { $('#camErr').textContent = 'This browser cannot access the camera here. Use a current browser on http://localhost or HTTPS.'; return; }
  try {
    stream = await navigator.mediaDevices.getUserMedia({video: {width: {ideal: state.capture.width}, height: {ideal: state.capture.height}, facingMode: 'user'}, audio: false});
    $('#pv').srcObject = stream; $('#pvMsg').hidden = true; $('#check').disabled = false; $('#begin').disabled = false;
    stream.getVideoTracks()[0].addEventListener('ended', () => { if (!submitted) cameraLost(); });
  } catch (e) { $('#camErr').textContent = camError(e); }
};
function grab(video, quality) {
  const w = state.capture.width, h = Math.round(w * (video.videoHeight || 480) / (video.videoWidth || 640));
  cap.width = w; cap.height = h; cap.getContext('2d').drawImage(video, 0, 0, w, h);
  return new Promise(res => cap.toBlob(res, 'image/jpeg', quality));
}
$('#check').onclick = async () => {
  const box = $('#chk'); box.hidden = false; box.className = 'check-result'; box.textContent = 'Checking...';
  try {
    const blob = await grab($('#pv'), 0.7);
    const r = await fetch('/api/student/camera-check', {method: 'POST', body: blob, headers: {'Content-Type': 'image/jpeg'}});
    const d = await r.json(); if (!r.ok) throw new Error(d.error);
    box.className = 'check-result ' + (d.ok ? 'ok' : 'bad'); box.textContent = d.message;
  } catch (e) { box.className = 'check-result bad'; box.textContent = e.message; }
};
$('#begin').onclick = async () => {
  $('#begin').disabled = true;
  try {
    await api('/api/student/start', {json: {}});
    state = await api('/api/student/state');
    endAt = Date.now() + state.remaining_s * 1000;
    $('#lv').srcObject = stream; show('s3'); $('#timer').hidden = false;
    await loadQuestions(); startMonitoring(); tick(); tickTimer = setInterval(tick, 500);
  } catch (e) { $('#camErr').textContent = e.message; $('#begin').disabled = false; }
};

async function loadQuestions() {
  const d = await api('/api/student/questions');
  $('#qs').innerHTML = d.questions.map((q, i) => `<div class="q"><div class="qt">${i + 1}. ${esc(q.text)}</div>` +
    ['A', 'B', 'C', 'D'].map(o => `<label><input type="radio" name="q${q.id}" value="${o}" ${d.answers[q.id] === o ? 'checked' : ''}><span>${o}. ${esc(q['option_' + o.toLowerCase()])}</span></label>`).join('') + '</div>').join('')
    || '<div class="q">This examination has no questions yet.</div>';
  window._qn = d.questions.length; progress();
}
function progress() { $('#prog').textContent = `${$$('#qs input:checked').length} of ${window._qn || 0} answered`; }
$('#qs').addEventListener('change', async e => {
  if (e.target.type !== 'radio') return; progress();
  try { await api('/api/student/answer', {json: {question_id: +e.target.name.slice(1), option: e.target.value}}); }
  catch (er) { toast('Answer not saved: ' + er.message, true); }
});

function tick() {
  const left = Math.max(0, Math.ceil((endAt - Date.now()) / 1000));
  $('#tv').textContent = fmtTime(left); $('#timer').classList.toggle('low', left <= 60);
  if (left === 0 && !submitted) doSubmit(true);
}

/* ---- monitoring loop: capture -> POST jpeg -> OpenCV on server -> JSON -> UI ---- */
function startMonitoring() {
  const v = $('#lv');
  capTimer = setInterval(async () => {
    if (inFlight || submitted || !v.videoWidth) return;      // never queue frames: skip if the previous one is pending
    inFlight = true;
    try {
      const blob = await grab(v, state.capture.jpeg_quality);
      const r = await fetch('/api/student/frame', {method: 'POST', body: blob, headers: {'Content-Type': 'image/jpeg'}});
      const d = await r.json();
      if (r.status === 410) { toast(d.error, true); doSubmit(true); return; }
      if (!r.ok) throw new Error(d.error || 'frame rejected');
      failCount = 0; if (!d.throttled) paint(d);
    } catch (e) { failCount++; if (failCount >= 3) setMon('warning', 'Connection problem', 'Frames are not reaching the server. Your answers are still saved.'); }
    finally { inFlight = false; }
  }, state.capture.interval_ms);
}
const monText = {normal: ['Monitoring active', 'Face detected'], warning: ['Check your position', 'Keep your face in the frame and stay alone.'], suspicious: ['Activity flagged', 'An event was recorded for your teacher to review.']};
function setMon(s, t, d) { $('#mon').className = 'mon ' + s; $('#monT').textContent = t; $('#monD').textContent = d; }
function paint(d) {
  const [t, x] = monText[d.status];
  setMon(d.status, t, d.status === 'normal' ? (d.face_count === 1 ? 'Face detected' : x) : (d.face_count === 0 ? 'No face visible. ' + x : d.face_count > 1 ? 'More than one face visible.' : x));
  const o = $('#ov'), c = o.getContext('2d'), w = o.clientWidth, h = o.clientHeight; o.width = w; o.height = h; c.clearRect(0, 0, w, h);
  c.lineWidth = 2; c.strokeStyle = d.face_count > 1 ? '#C44D4D' : '#27845A';
  d.faces.forEach(([fx, fy, fw, fh]) => c.strokeRect(fx * w, fy * h, fw * w, fh * h));   // overlay is mirrored by CSS like the video
}
function cameraLost() { setMon('suspicious', 'Camera stopped', 'Reconnect your camera or tell your teacher.'); toast('Camera stopped. Reconnect it to continue monitoring.', true); }

/* ---- submit ---- */
$('#submit').onclick = () => {
  const un = (window._qn || 0) - $$('#qs input:checked').length;
  $('#cmb').textContent = un > 0 ? `${un} question${un > 1 ? 's are' : ' is'} unanswered. You cannot change answers after submitting.` : 'You cannot change your answers after submitting.';
  $('#cm').classList.add('open');
};
$('#cmNo').onclick = () => $('#cm').classList.remove('open');
$('#cmYes').onclick = () => doSubmit(false);
async function doSubmit(timedOut) {
  if (submitted) return; submitted = true; $('#cm').classList.remove('open');
  clearInterval(capTimer); clearInterval(tickTimer);
  try {
    const d = await api('/api/student/submit', {json: {timed_out: !!timedOut}});
    if (stream) stream.getTracks().forEach(t => t.stop());       // stop camera access
    $('#lv').srcObject = null; $('#timer').hidden = true;
    $('#doneAns').textContent = ` (${d.answered} of ${d.total} questions answered)`; $('#ref').textContent = d.reference; $('#doneAt').textContent = d.submitted_at || '';
    show('s4');
  } catch (e) { submitted = false; toast('Submission failed: ' + e.message + ' Try again.', true); startMonitoring(); tickTimer = setInterval(tick, 500); }
}
window.addEventListener('pagehide', () => { if (stream && submitted) stream.getTracks().forEach(t => t.stop()); });
init();
