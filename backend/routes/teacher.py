import csv
import io
import json
import sqlite3
import time
from datetime import datetime

from flask import Blueprint, Response, abort, jsonify, render_template, request, send_file, session

from .. import config
from ..database import get_db, now_str, load_settings
from ..image_processing.rules import EVENT_TYPES
from ..services import evidence as ev_svc
from ..services.monitor import registry
from ..utils.helpers import api_error, new_access_code, rows, teacher_required

bp = Blueprint("teacher", __name__)

SEVERITY_ORDER = "CASE e.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END"


# ----------------------------------------------------------------------------- pages
@bp.route("/teacher")
@teacher_required
def dashboard():
    return render_template("dashboard.html", active="dashboard")


@bp.route("/teacher/exams")
@teacher_required
def exams():
    db = get_db()
    data = rows(db.execute("""
        SELECT x.*, (SELECT COUNT(*) FROM exam_participants p JOIN exam_sessions s ON s.participant_id=p.id
                      WHERE p.exam_id=x.id AND s.source='webcam') AS participants,
               (SELECT COUNT(*) FROM questions q WHERE q.exam_id=x.id) AS question_count,
               (SELECT COUNT(*) FROM suspicious_events e WHERE e.exam_id=x.id AND e.source='webcam') AS event_count
        FROM examinations x ORDER BY x.created_at DESC, x.id DESC"""))
    return render_template("exams.html", active="exams", exams=data)


@bp.route("/teacher/exams/<int:exam_id>")
@teacher_required
def exam_detail(exam_id):
    db = get_db()
    exam = db.execute("SELECT * FROM examinations WHERE id=?", (exam_id,)).fetchone()
    if not exam:
        abort(404)
    questions = rows(db.execute("SELECT * FROM questions WHERE exam_id=? ORDER BY position,id", (exam_id,)))
    parts = rows(db.execute("""
        SELECT s.id AS session_id, st.full_name, st.student_no, s.status, s.created_at, s.started_at, s.ended_at,
               s.score, s.total_questions, s.frames_processed,
               (SELECT COUNT(*) FROM suspicious_events e WHERE e.session_id=s.id) AS events
        FROM exam_sessions s JOIN students st ON st.id=s.student_id
        WHERE s.exam_id=? AND s.source='webcam' ORDER BY s.created_at DESC""", (exam_id,)))
    return render_template("exam_detail.html", active="exams", exam=dict(exam), questions=questions, participants=parts)


@bp.route("/teacher/live")
@teacher_required
def live():
    return render_template("live.html", active="live")


@bp.route("/teacher/events")
@teacher_required
def events_page():
    db = get_db()
    return render_template("events.html", active="events",
                           exams=rows(db.execute("SELECT id,title FROM examinations ORDER BY title")),
                           types=[{"key": k, "label": v[0]} for k, v in EVENT_TYPES.items()])


@bp.route("/teacher/reports")
@teacher_required
def reports_page():
    return render_template("reports.html", active="reports",
                           exams=rows(get_db().execute("SELECT id,title FROM examinations ORDER BY title")))


@bp.route("/teacher/settings")
@teacher_required
def settings_page():
    return render_template("settings.html", active="settings")


@bp.route("/teacher/testlab")
@teacher_required
def testlab_page():
    from ..services.scenarios import SCENARIOS
    db = get_db()
    return render_template("testlab.html", active="testlab",
                           exams=rows(db.execute("SELECT id,title FROM examinations ORDER BY title")),
                           scenarios=[{"key": k, "title": v[0], "desc": v[1]} for k, v in SCENARIOS.items()])


@bp.route("/teacher/sessions/<int:sid>/report")
@teacher_required
def session_report(sid):
    db = get_db()
    s = db.execute("""SELECT s.*, st.full_name, st.student_no, x.title, x.duration_minutes, x.access_code
                      FROM exam_sessions s JOIN students st ON st.id=s.student_id JOIN examinations x ON x.id=s.exam_id
                      WHERE s.id=?""", (sid,)).fetchone()
    if not s:
        abort(404)
    evs = rows(db.execute("""SELECT e.*, (SELECT id FROM evidence_screenshots WHERE event_id=e.id) AS evidence_id
                             FROM suspicious_events e WHERE e.session_id=? ORDER BY e.occurred_at""", (sid,)))
    by_type = {}
    for e in evs:
        by_type[e["label"]] = by_type.get(e["label"], 0) + 1
    return render_template("session_report.html", active="reports", s=dict(s), events=evs, by_type=by_type,
                           generated=now_str())


# ----------------------------------------------------------------------------- helpers
def _event_filters(args, alias="e"):
    where, params = [], []
    if args.get("simulated") != "1" and args.get("source") not in ("simulated", "all"):
        where.append(f"{alias}.source='webcam'")
    if args.get("source") == "simulated":
        where.append(f"{alias}.source='simulated'")
    if args.get("exam"):
        where.append(f"{alias}.exam_id=?"); params.append(args["exam"])
    if args.get("student"):
        where.append("(st.full_name LIKE ? OR st.student_no LIKE ?)"); params += [f"%{args['student']}%"] * 2
    if args.get("type"):
        where.append(f"{alias}.event_type=?"); params.append(args["type"])
    if args.get("severity"):
        where.append(f"{alias}.severity=?"); params.append(args["severity"])
    if args.get("review"):
        where.append(f"{alias}.review_status=?"); params.append(args["review"])
    if args.get("from"):
        where.append(f"date({alias}.occurred_at)>=date(?)"); params.append(args["from"])
    if args.get("to"):
        where.append(f"date({alias}.occurred_at)<=date(?)"); params.append(args["to"])
    if args.get("session"):
        where.append(f"{alias}.session_id=?"); params.append(args["session"])
    return (" WHERE " + " AND ".join(where)) if where else "", params


EVENT_SELECT = """SELECT e.id, e.session_id, e.exam_id, e.event_type, e.label, e.severity, e.detail, e.occurred_at,
       e.review_status, e.review_note, e.reviewed_at, e.source, e.metrics_json,
       st.full_name AS student_name, st.student_no, x.title AS exam_title,
       (SELECT id FROM evidence_screenshots v WHERE v.event_id=e.id) AS evidence_id
  FROM suspicious_events e JOIN students st ON st.id=e.student_id JOIN examinations x ON x.id=e.exam_id"""


def _event_dict(r):
    d = dict(r)
    d["metrics"] = json.loads(d.pop("metrics_json") or "{}")
    return d


# ----------------------------------------------------------------------------- JSON API
@bp.route("/api/dashboard")
@teacher_required
def api_dashboard():
    db = get_db()
    q1 = lambda sql, *p: db.execute(sql, p).fetchone()[0]  # noqa: E731
    stale = f"datetime(last_frame_at) >= datetime('now','localtime','-{config.STALE_AFTER_S + 10} seconds')"
    stats = {
        "total_exams": q1("SELECT COUNT(*) FROM examinations"),
        "open_exams": q1("SELECT COUNT(*) FROM examinations WHERE status='open'"),
        "participants": q1("SELECT COUNT(DISTINCT student_id) FROM exam_sessions WHERE source='webcam'"),
        "live_now": q1(f"SELECT COUNT(*) FROM exam_sessions WHERE status='in_progress' AND source='webcam' AND {stale}"),
        "events": q1("SELECT COUNT(*) FROM suspicious_events WHERE source='webcam'"),
        "pending": q1("SELECT COUNT(*) FROM suspicious_events WHERE source='webcam' AND review_status='pending'"),
    }
    by_type = rows(db.execute("SELECT label, COUNT(*) AS n FROM suspicious_events WHERE source='webcam' GROUP BY label ORDER BY n DESC"))
    by_exam = rows(db.execute("""SELECT x.title, COUNT(e.id) AS n FROM examinations x
        LEFT JOIN suspicious_events e ON e.exam_id=x.id AND e.source='webcam' GROUP BY x.id ORDER BY x.created_at"""))
    activity = rows(db.execute("""SELECT st.full_name, st.student_no, x.title, s.status, s.id AS session_id,
        COALESCE(s.ended_at, s.started_at, s.created_at) AS at
        FROM exam_sessions s JOIN students st ON st.id=s.student_id JOIN examinations x ON x.id=s.exam_id
        WHERE s.source='webcam' ORDER BY at DESC LIMIT 8"""))
    recent = [_event_dict(r) for r in db.execute(EVENT_SELECT + " WHERE e.source='webcam' ORDER BY e.occurred_at DESC, e.id DESC LIMIT 8")]
    return jsonify(stats=stats, by_type=by_type, by_exam=by_exam, activity=activity, recent=recent)


@bp.route("/api/exams", methods=["POST"])
@teacher_required
def api_create_exam():
    d = request.get_json(silent=True) or {}
    title = (d.get("title") or "").strip()
    try:
        minutes = int(d.get("duration_minutes"))
    except (TypeError, ValueError):
        return api_error("Duration must be a whole number of minutes.")
    if not title:
        return api_error("Enter an examination name.")
    if not 1 <= minutes <= 480:
        return api_error("Duration must be between 1 and 480 minutes.")
    db = get_db()
    code = new_access_code(db)
    cur = db.execute("INSERT INTO examinations (title,instructions,duration_minutes,access_code,status,created_by,created_at) VALUES (?,?,?,?,?,?,?)",
                     (title, (d.get("instructions") or "").strip(), minutes, code, "open", session["teacher_id"], now_str()))
    db.commit()
    return jsonify(id=cur.lastrowid, access_code=code)


@bp.route("/api/exams/<int:exam_id>/status", methods=["POST"])
@teacher_required
def api_exam_status(exam_id):
    status = (request.get_json(silent=True) or {}).get("status")
    if status not in ("open", "closed"):
        return api_error("Invalid status.")
    db = get_db()
    db.execute("UPDATE examinations SET status=? WHERE id=?", (status, exam_id))
    db.commit()
    return jsonify(ok=True)


@bp.route("/api/exams/<int:exam_id>/code", methods=["POST"])
@teacher_required
def api_exam_code(exam_id):
    db = get_db()
    code = new_access_code(db)
    db.execute("UPDATE examinations SET access_code=? WHERE id=?", (code, exam_id))
    db.commit()
    return jsonify(access_code=code)


@bp.route("/api/exams/<int:exam_id>/questions", methods=["POST"])
@teacher_required
def api_add_question(exam_id):
    d = request.get_json(silent=True) or {}
    opts = [(d.get(k) or "").strip() for k in ("a", "b", "c", "d")]
    correct = (d.get("correct") or "").upper()
    if not (d.get("text") or "").strip() or not all(opts) or correct not in "ABCD" or not correct:
        return api_error("Enter the question, all four options and the correct answer.")
    db = get_db()
    pos = db.execute("SELECT COALESCE(MAX(position),0)+1 FROM questions WHERE exam_id=?", (exam_id,)).fetchone()[0]
    db.execute("INSERT INTO questions (exam_id,position,text,option_a,option_b,option_c,option_d,correct_option) VALUES (?,?,?,?,?,?,?,?)",
               (exam_id, pos, d["text"].strip(), *opts, correct))
    db.commit()
    return jsonify(ok=True)


@bp.route("/api/questions/<int:qid>", methods=["DELETE"])
@teacher_required
def api_delete_question(qid):
    db = get_db()
    try:
        db.execute("DELETE FROM questions WHERE id=?", (qid,))
        db.commit()
    except sqlite3.Error:
        return api_error("The question could not be deleted.", 500)
    return jsonify(ok=True)


@bp.route("/api/live")
@teacher_required
def api_live():
    db = get_db()
    out = []
    for s in db.execute("""SELECT s.id, s.started_at, s.last_frame_at, s.frames_processed, st.full_name, st.student_no,
                 x.title, x.duration_minutes,
                 (SELECT COUNT(*) FROM suspicious_events e WHERE e.session_id=s.id) AS events
                 FROM exam_sessions s JOIN students st ON st.id=s.student_id JOIN examinations x ON x.id=s.exam_id
                 WHERE s.status='in_progress' AND s.source='webcam' ORDER BY s.started_at DESC"""):
        d = dict(s)
        m = registry.get(s["id"])
        d["connected"] = bool(m and m.last_seen and time.monotonic() - m.last_seen < config.STALE_AFTER_S)
        d["status"] = (m.status if m else "normal") if d["connected"] else "offline"
        d["face_count"] = m.result["face_count"] if m and m.result else None
        d["remaining_s"] = _remaining(d["started_at"], d["duration_minutes"])
        out.append(d)
    return jsonify(sessions=out)


def _remaining(started_at, minutes):
    if not started_at:
        return minutes * 60
    start = datetime.strptime(started_at, "%Y-%m-%d %H:%M:%S")
    return max(0, int(minutes * 60 - (datetime.now() - start).total_seconds()))


@bp.route("/api/live/<int:sid>")
@teacher_required
def api_live_detail(sid):
    db = get_db()
    s = db.execute("""SELECT s.id, s.status AS session_status, s.started_at, s.frames_processed, st.full_name, st.student_no, x.title, x.duration_minutes
        FROM exam_sessions s JOIN students st ON st.id=s.student_id JOIN examinations x ON x.id=s.exam_id WHERE s.id=?""", (sid,)).fetchone()
    if not s:
        return api_error("Session not found.", 404)
    m = registry.get(sid)
    connected = bool(m and m.last_seen and time.monotonic() - m.last_seen < config.STALE_AFTER_S)
    r = m.result if m else None
    timeline = [_event_dict(x) for x in db.execute(EVENT_SELECT + " WHERE e.session_id=? ORDER BY e.occurred_at DESC, e.id DESC LIMIT 15", (sid,))]
    return jsonify(
        session=dict(s), connected=connected,
        status=(m.status if m else "normal") if connected else "offline",
        remaining_s=_remaining(s["started_at"], s["duration_minutes"]) if s["session_status"] == "in_progress" else 0,
        face_count=r["face_count"] if r else None, pose=r["pose"] if r else None,
        motion_pct=r["motion_pct"] if r else None, brightness=r["brightness"] if r else None,
        processing_ms=r["processing_ms"] if r else None, conditions=m.cond if m else {},
        events_total=db.execute("SELECT COUNT(*) FROM suspicious_events WHERE session_id=?", (sid,)).fetchone()[0],
        timeline=timeline)


@bp.route("/api/live/<int:sid>/frame")
@teacher_required
def api_live_frame(sid):
    m = registry.get(sid)
    if not m or not m.preview:
        return Response(status=204)
    resp = Response(m.preview, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/api/events")
@teacher_required
def api_events():
    where, params = _event_filters(request.args)
    sql = EVENT_SELECT + where + " ORDER BY e.occurred_at DESC, e.id DESC LIMIT ?"
    limit = min(int(request.args.get("limit", 300)), 1000)
    return jsonify(events=[_event_dict(r) for r in get_db().execute(sql, params + [limit])])


@bp.route("/api/events/<int:eid>/review", methods=["POST"])
@teacher_required
def api_review(eid):
    d = request.get_json(silent=True) or {}
    status = d.get("status")
    if status not in ("pending", "cleared", "flagged"):
        return api_error("Invalid review status.")
    db = get_db()
    db.execute("UPDATE suspicious_events SET review_status=?, review_note=?, reviewed_at=?, reviewed_by=? WHERE id=?",
               (status, (d.get("note") or "").strip()[:500], now_str(), session["teacher_id"], eid))
    db.commit()
    return jsonify(ok=True)


@bp.route("/evidence/<int:event_id>/<kind>")
@teacher_required
def evidence_file(event_id, kind):
    row = get_db().execute("SELECT * FROM evidence_screenshots WHERE event_id=?", (event_id,)).fetchone()
    if not row or kind not in ("raw", "annotated"):
        abort(404)
    p = ev_svc.evidence_path(row["annotated_path"] if kind == "annotated" else row["file_path"])
    if p is None:
        abort(404)            # file removed from disk; UI shows a 'missing' message
    return send_file(p, mimetype="image/jpeg", max_age=3600)


@bp.route("/api/reports")
@teacher_required
def api_reports():
    db = get_db()
    args = request.args
    where, params = _event_filters(args)
    sim_clause = "" if args.get("simulated") == "1" else " AND s.source='webcam'"
    ex = " AND s.exam_id=:ex" if args.get("exam") else ""
    p = {"ex": args.get("exam")}
    totals = {
        "exams": db.execute("SELECT COUNT(*) FROM examinations").fetchone()[0],
        "students": db.execute(f"SELECT COUNT(DISTINCT s.student_id) FROM exam_sessions s WHERE 1=1{sim_clause}{ex}", p).fetchone()[0],
        "sessions": db.execute(f"SELECT COUNT(*) FROM exam_sessions s WHERE s.status IN ('submitted','expired'){sim_clause}{ex}", p).fetchone()[0],
        "events": db.execute("SELECT COUNT(*) FROM suspicious_events e JOIN students st ON st.id=e.student_id" + where, params).fetchone()[0],
    }
    by_type = rows(db.execute("SELECT e.label, e.severity, COUNT(*) AS n FROM suspicious_events e JOIN students st ON st.id=e.student_id" + where + " GROUP BY e.event_type ORDER BY n DESC", params))
    by_student = rows(db.execute(
        "SELECT st.full_name, st.student_no, x.title AS exam_title, COUNT(*) AS n, SUM(e.severity='high') AS high, MAX(e.occurred_at) AS last_at "
        "FROM suspicious_events e JOIN students st ON st.id=e.student_id JOIN examinations x ON x.id=e.exam_id" + where +
        " GROUP BY e.student_id, e.exam_id ORDER BY n DESC", params))
    exam_where = " AND x.id=:ex" if args.get("exam") else ""
    src = "" if args.get("simulated") == "1" else "AND s.source='webcam'"
    by_exam = rows(db.execute(f"""
        SELECT x.id, x.title, x.status,
          (SELECT COUNT(DISTINCT s.student_id) FROM exam_sessions s WHERE s.exam_id=x.id {src}) AS students,
          (SELECT COUNT(*) FROM exam_sessions s WHERE s.exam_id=x.id AND s.status IN ('submitted','expired') {src}) AS completed,
          (SELECT COUNT(*) FROM suspicious_events e WHERE e.exam_id=x.id {src.replace('s.source','e.source')}) AS events
        FROM examinations x WHERE 1=1 {exam_where} ORDER BY x.created_at DESC""", p))
    sessions = rows(db.execute(f"""
        SELECT s.id, st.full_name, st.student_no, x.title, s.status, s.started_at, s.ended_at, s.score, s.total_questions, s.source,
          (SELECT COUNT(*) FROM suspicious_events e WHERE e.session_id=s.id) AS events
        FROM exam_sessions s JOIN students st ON st.id=s.student_id JOIN examinations x ON x.id=s.exam_id
        WHERE s.status IN ('submitted','expired'){sim_clause}{ex} ORDER BY s.ended_at DESC LIMIT 100""", p))
    return jsonify(totals=totals, by_type=by_type, by_student=by_student, by_exam=by_exam, sessions=sessions)


@bp.route("/api/reports/export.csv")
@teacher_required
def export_csv():
    where, params = _event_filters(request.args)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["event_id", "occurred_at", "student", "student_id", "examination", "event", "severity", "review_status", "source", "detail"])
    for r in get_db().execute(EVENT_SELECT + where + " ORDER BY e.occurred_at", params):
        w.writerow([r["id"], r["occurred_at"], r["student_name"], r["student_no"], r["exam_title"], r["label"], r["severity"], r["review_status"], r["source"], r["detail"]])
    return Response(buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=examguard_events.csv"})


@bp.route("/api/settings", methods=["GET", "POST"])
@teacher_required
def api_settings():
    db = get_db()
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        if d.get("reset"):
            db.execute("DELETE FROM settings")
            db.commit()
            return jsonify(ok=True)
        for key, default, _l, _u, lo, hi, _st, _h in config.DETECTION_META:
            if key in d:
                try:
                    v = float(d[key])
                except (TypeError, ValueError):
                    return api_error(f"'{key}' must be a number.")
                if not lo <= v <= hi:
                    return api_error(f"'{key}' must be between {lo} and {hi}.")
                v = int(v) if isinstance(default, int) else v
                db.execute("INSERT INTO settings (key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(v)))
        db.commit()
        return jsonify(ok=True)
    vals = load_settings(db)
    return jsonify(settings=[{"key": k, "label": l, "unit": u, "min": lo, "max": hi, "step": st, "help": h,
                              "value": vals[k], "default": dflt} for k, dflt, l, u, lo, hi, st, h in config.DETECTION_META])
