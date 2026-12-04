let sel = null, timerFrame = null, listTimer = null, detailTimer = null, remaining = 0, lastTick = 0;
const stateText = {normal: 'Normal', warning: 'Warning: unusual condition detected', suspicious: 'Suspicious activity detected', offline: 'Student camera is not sending frames'};
const poseText = {center: 'Centre of frame', left: 'Left edge', right: 'Right edge', up: 'Top edge', down: 'Bottom edge', turned_left: 'Head turned (left profile)', turned_right: 'Head turned (right profile)', none: 'No face found', multiple: 'Several faces (position not judged)'};

async function loadList() {
  try {
    const d = await api('/api/live');
    $('#list').innerHTML = d.sessions.map(s => `<a href="#" data-id="${s.id}" class="${s.id == sel ? 'sel' : ''}"><b>${esc(s.full_name)}</b> <span class="muted small">${esc(s.student_no)}</span><div class="small muted">${esc(s.title)}</div><span class="tag ${s.status}">${stateText[s.status] ? ({normal:'Normal',warning:'Warning',suspicious:'Suspicious',offline:'Offline'})[s.status] : s.status}</span> <span class="small muted">${s.events} event${s.events == 1 ? '' : 's'}</span></a>`).join('')
      || '<div class="empty">No student is taking an examination right now.</div>';
    if (!sel && d.sessions.length) select(d.sessions[0].id);
    if (sel && !d.sessions.find(s => s.id == sel)) { $('#detail').innerHTML = '<div class="panel"><div class="empty">This session has ended. Open its report from the Reports page.</div></div>'; sel = null; }
  } catch (e) { $('#list').innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}
$('#list').addEventListener('click', e => { const a = e.target.closest('a[data-id]'); if (a) { e.preventDefault(); select(+a.dataset.id); } });

function select(id) {
  sel = id; build(); refresh(); loadList();
}
function build() {
  $('#detail').innerHTML = `<div class="live-grid"><div>
    <div class="video-frame" id="vf"><img id="img" alt="Live webcam frame with detected faces" hidden><div class="none" id="none">Waiting for the first frame from the student...</div><div class="state" id="st"></div></div>
    <section class="panel" style="margin-top:16px"><header><h2 id="who"></h2><span class="muted small" id="exam"></span></header>
    <div class="metrics"><div><div class="v" id="mf">-</div><div class="l">Faces detected</div></div><div><div class="v" id="mt">-</div><div class="l">Time remaining</div></div><div><div class="v" id="me">-</div><div class="l">Suspicious events</div></div><div><div class="v" id="mm">-</div><div class="l">Frame change (motion)</div></div></div>
    <div class="proc" id="proc"></div></section></div>
    <section class="panel"><header><h2>Event timeline</h2></header><ul class="timeline" id="tl"></ul></section></div>`;
}
let imgBusy = false;
function refreshImg() {
  if (!sel || imgBusy) return; imgBusy = true;
  fetch(`/api/live/${sel}/frame?t=${Date.now()}`).then(r => r.status === 200 ? r.blob() : null).then(b => {
    if (b && $('#img')) { const old = $('#img').src; $('#img').src = URL.createObjectURL(b); $('#img').hidden = false; $('#none').hidden = true; if (old.startsWith('blob:')) URL.revokeObjectURL(old); }
  }).catch(() => {}).finally(() => imgBusy = false);
}
async function refresh() {
  if (!sel) return;
  try {
    const d = await api('/api/live/' + sel);
    if (!$('#vf')) return;
    $('#vf').className = 'video-frame ' + d.status;
    $('#st').textContent = stateText[d.status];
    $('#who').textContent = `${d.session.full_name} (${d.session.student_no})`; $('#exam').textContent = d.session.title;
    $('#mf').textContent = d.face_count ?? '-'; $('#me').textContent = d.events_total; $('#mm').textContent = d.motion_pct != null ? d.motion_pct + '%' : '-';
    remaining = d.remaining_s; lastTick = Date.now(); $('#mt').textContent = fmtTime(remaining);
    const c = d.conditions || {};
    $('#proc').innerHTML = d.connected ? `Head position: <b>${poseText[d.pose] || '-'}</b><br>No-face timer: <b>${c.no_face_s || 0}s</b>; multiple-face timer: <b>${c.multi_face_s || 0}s</b>; head-away timer: <b>${c.head_away_s || 0}s</b><br>Motion timer: <b>${c.motion_s || 0}s</b>; head movements in window: <b>${c.recent_head_moves || 0}</b><br>Brightness: <b>${d.brightness}</b>; processing time: <b>${d.processing_ms} ms</b>`
      : 'No recent frames from this student.';
    $('#tl').innerHTML = d.timeline.map(e => `<li><b>${esc(e.label)}</b> ${sevTag(e.severity)}<time>${esc(e.occurred_at)}</time><div class="small muted">${esc(e.detail)}</div></li>`).join('') || '<li class="muted">No suspicious events recorded for this session.</li>';
  } catch (e) { if ($('#st')) $('#st').textContent = e.message; }
}
setInterval(() => { if (sel && $('#mt') && remaining > 0) { const left = Math.max(0, remaining - Math.floor((Date.now() - lastTick) / 1000)); $('#mt').textContent = fmtTime(left); } }, 1000);
setInterval(refreshImg, 1200); setInterval(refresh, 1500); setInterval(loadList, 5000); loadList();
