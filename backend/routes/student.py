import time
from datetime import datetime

from flask import Blueprint, jsonify, render_template, request, session

from .. import config
from ..database import get_db, now_str
from ..image_processing import FrameAnalyzer
from ..services.monitor import decode_jpeg, finalize_session, process_frame, registry
from ..utils.helpers import api_error

bp = Blueprint("student", __name__)


@bp.route("/")
def join_page():
    return render_template("student_join.html")


@bp.route("/exam")
def exam_page():
    return render_template("student_exam.html")


def _session_row(db):
    sid = session.get("sid")
    if not sid:
        return None
    return db.execute("""SELECT s.*, st.full_name, st.student_no, x.title, x.instructions, x.duration_minutes
        FROM exam_sessions s JOIN students st ON st.id=s.student_id JOIN examinations x ON x.id=s.exam_id
        WHERE s.id=? AND s.source='webcam'""", (sid,)).fetchone()


def _remaining(s):
    if not s["started_at"]:
        return s["duration_minutes"] * 60
    start = datetime.strptime(s["started_at"], "%Y-%m-%d %H:%M:%S")
    return int(s["duration_minutes"] * 60 - (datetime.now() - start).total_seconds())


@bp.route("/api/student/join", methods=["POST"])
def api_join():
    d = request.get_json(silent=True) or {}
    name, no, code = (d.get("name") or "").strip(), (d.get("student_id") or "").strip(), (d.get("code") or "").strip().upper()
    if not name or not no or not code:
        return api_error("Enter your name, student ID and the access code.")
    if len(name) > 80 or len(no) > 30:
        return api_error("Name or student ID is too long.")
    db = get_db()
    exam = db.execute("SELECT * FROM examinations WHERE access_code=?", (code,)).fetchone()
    if not exam:
        return api_error("This access code is not valid. Check it with your teacher.", 404)
    if exam["status"] != "open":
        return api_error("This examination is closed.", 403)
    st = db.execute("SELECT * FROM students WHERE student_no=?", (no,)).fetchone()
    if st:
        db.execute("UPDATE students SET full_name=? WHERE id=?", (name, st["id"]))
        sid_student = st["id"]
    else:
        sid_student = db.execute("INSERT INTO students (student_no,full_name,created_at) VALUES (?,?,?)", (no, name, now_str())).lastrowid
    part = db.execute("SELECT id FROM exam_participants WHERE exam_id=? AND student_id=?", (exam["id"], sid_student)).fetchone()
    pid = part["id"] if part else db.execute("INSERT INTO exam_participants (exam_id,student_id,joined_at) VALUES (?,?,?)",
                                              (exam["id"], sid_student, now_str())).lastrowid
    s = db.execute("SELECT * FROM exam_sessions WHERE participant_id=? AND source='webcam' ORDER BY id DESC LIMIT 1", (pid,)).fetchone()
    if s and s["status"] in ("submitted", "expired"):
        db.commit()
        return api_error("You have already submitted this examination.", 409)
    if s:
        sid = s["id"]
    else:
        sid = db.execute("INSERT INTO exam_sessions (exam_id,student_id,participant_id,status,source,created_at) VALUES (?,?,?,?,?,?)",
                         (exam["id"], sid_student, pid, "ready", "webcam", now_str())).lastrowid
    db.commit()
    session.clear()
    session["sid"] = sid
    return jsonify(ok=True)


@bp.route("/api/student/state")
def api_state():
    s = _session_row(get_db())
    if not s:
        return api_error("No active examination session. Enter your details again.", 401)
    return jsonify(
        student={"name": s["full_name"], "student_id": s["student_no"]},
        exam={"title": s["title"], "instructions": [l for l in s["instructions"].splitlines() if l.strip()],
              "duration_minutes": s["duration_minutes"]},
        status=s["status"], remaining_s=max(0, _remaining(s)), capture=config.CLIENT_CAPTURE)


@bp.route("/api/student/camera-check", methods=["POST"])
def api_camera_check():
    """One-off check requested by the student's 'Run camera check' button. Nothing is stored."""
    s = _session_row(get_db())
    if not s:
        return api_error("Session expired.", 401)
    data = request.get_data()
    if not data or len(data) > config.MAX_FRAME_BYTES:
        return api_error("Invalid frame.")
    try:
        r = FrameAnalyzer().analyze(decode_jpeg(data))
    except ValueError as e:
        return api_error(str(e))
    msg, ok = "Your face is clearly visible.", True
    if r["face_count"] == 0:
        msg, ok = "No face found. Face the camera, add light and move closer.", False
    elif r["face_count"] > 1:
        msg, ok = "More than one face found. You must be alone during the exam.", False
    elif r["brightness"] < 60:
        msg, ok = "Face found, but the image is dark. More light is recommended.", True
    return jsonify(ok=ok, message=msg, face_count=r["face_count"], faces=r["faces"], brightness=r["brightness"])


@bp.route("/api/student/start", methods=["POST"])
def api_start():
    db = get_db()
    s = _session_row(db)
    if not s:
        return api_error("Session expired.", 401)
    if s["status"] in ("submitted", "expired"):
        return api_error("This examination is already finished.", 409)
    if s["status"] == "ready":
        db.execute("UPDATE exam_sessions SET status='in_progress', started_at=? WHERE id=?", (now_str(), s["id"]))
        db.commit()
    registry.get_or_create(db, s["id"])
    return jsonify(ok=True)


def _check_active(db):
    s = _session_row(db)
    if not s:
        return None, (api_error("Session expired.", 401))
    if s["status"] != "in_progress":
        return None, (api_error("The examination is not in progress.", 409))
    if _remaining(s) < -config.SUBMIT_GRACE_S:
        finalize_session(db, s["id"], "expired")
        return None, (api_error("The time limit has passed. Your answers were submitted automatically.", 410))
    return s, None


@bp.route("/api/student/frame", methods=["POST"])
def api_frame():
    db = get_db()
    s, err = _check_active(db)
    if err:
        return err
    data = request.get_data()
    if not data or len(data) > config.MAX_FRAME_BYTES:
        return api_error("Invalid frame size.")
    mon = registry.get_or_create(db, s["id"])
    if mon.last_seen and time.monotonic() - mon.last_seen < config.MIN_FRAME_GAP_S:
        return jsonify(throttled=True)
    try:
        frame = decode_jpeg(data)
    except ValueError as e:
        return api_error(str(e))
    try:
        res = process_frame(db, mon, frame)
    except Exception:    # noqa: BLE001 - a bad frame must never end the exam
        import logging
        logging.getLogger("examguard").exception("frame processing failed")
        return api_error("This frame could not be processed.", 500)
    res["remaining_s"] = max(0, _remaining(s))
    res["events_total"] = db.execute("SELECT COUNT(*) FROM suspicious_events WHERE session_id=?", (s["id"],)).fetchone()[0]
    return jsonify(res)


@bp.route("/api/student/questions")
def api_questions():
    db = get_db()
    s = _session_row(db)
    if not s:
        return api_error("Session expired.", 401)
    qs = [dict(r) for r in db.execute("SELECT id,position,text,option_a,option_b,option_c,option_d FROM questions WHERE exam_id=? ORDER BY position,id", (s["exam_id"],))]
    saved = {r["question_id"]: r["selected_option"] for r in db.execute("SELECT question_id,selected_option FROM answers WHERE session_id=?", (s["id"],))}
    return jsonify(questions=qs, answers=saved)


@bp.route("/api/student/answer", methods=["POST"])
def api_answer():
    db = get_db()
    s, err = _check_active(db)
    if err:
        return err
    d = request.get_json(silent=True) or {}
    opt = (d.get("option") or "").upper()
    q = db.execute("SELECT id FROM questions WHERE id=? AND exam_id=?", (d.get("question_id"), s["exam_id"])).fetchone()
    if not q or opt not in ("A", "B", "C", "D"):
        return api_error("Invalid answer.")
    db.execute("INSERT INTO answers (session_id,question_id,selected_option,answered_at) VALUES (?,?,?,?) "
               "ON CONFLICT(session_id,question_id) DO UPDATE SET selected_option=excluded.selected_option, answered_at=excluded.answered_at",
               (s["id"], q["id"], opt, now_str()))
    db.commit()
    return jsonify(ok=True)


@bp.route("/api/student/submit", methods=["POST"])
def api_submit():
    db = get_db()
    s = _session_row(db)
    if not s:
        return api_error("Session expired.", 401)
    if s["status"] in ("submitted", "expired"):
        pass
    else:
        timed_out = bool((request.get_json(silent=True) or {}).get("timed_out"))
        finalize_session(db, s["id"], "expired" if timed_out else "submitted")
    r = db.execute("SELECT * FROM exam_sessions WHERE id=?", (s["id"],)).fetchone()
    answered = db.execute("SELECT COUNT(*) FROM answers WHERE session_id=?", (s["id"],)).fetchone()[0]
    return jsonify(ok=True, answered=answered, total=r["total_questions"], submitted_at=r["ended_at"], reference=f"EG-{r['id']:05d}")
