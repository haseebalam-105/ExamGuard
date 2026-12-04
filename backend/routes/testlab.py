import shutil

from flask import Blueprint, jsonify, request

from .. import config
from ..database import get_db, now_str
from ..services.monitor import run_scenario
from ..services.scenarios import SCENARIOS
from ..utils.helpers import api_error, teacher_required

bp = Blueprint("testlab", __name__)


def _sim_student(db):
    st = db.execute("SELECT id FROM students WHERE student_no='SIM-0001'").fetchone()
    return st["id"] if st else db.execute("INSERT INTO students (student_no,full_name,created_at) VALUES ('SIM-0001','Simulated Test Student',?)", (now_str(),)).lastrowid


@bp.route("/api/testlab/run", methods=["POST"])
@teacher_required
def run():
    d = request.get_json(silent=True) or {}
    key = d.get("scenario")
    if key not in SCENARIOS:
        return api_error("Unknown scenario.")
    db = get_db()
    exam = db.execute("SELECT id FROM examinations WHERE id=?", (d.get("exam_id"),)).fetchone()
    if not exam:
        return api_error("Choose an examination.")
    stu = _sim_student(db)
    part = db.execute("SELECT id FROM exam_participants WHERE exam_id=? AND student_id=?", (exam["id"], stu)).fetchone()
    pid = part["id"] if part else db.execute("INSERT INTO exam_participants (exam_id,student_id,joined_at) VALUES (?,?,?)", (exam["id"], stu, now_str())).lastrowid
    sid = db.execute("INSERT INTO exam_sessions (exam_id,student_id,participant_id,status,source,created_at,started_at,ended_at) VALUES (?,?,?,?,?,?,?,?)",
                     (exam["id"], stu, pid, "submitted", "simulated", now_str(), now_str(), now_str())).lastrowid
    db.commit()
    events, frames = run_scenario(db, sid, SCENARIOS[key][2]())
    db.execute("UPDATE exam_sessions SET frames_processed=? WHERE id=?", (frames, sid))
    db.commit()
    return jsonify(session_id=sid, frames=frames, events=events, scenario=SCENARIOS[key][0])


@bp.route("/api/testlab/clear", methods=["POST"])
@teacher_required
def clear():
    db = get_db()
    ids = [r["id"] for r in db.execute("SELECT id FROM exam_sessions WHERE source='simulated'")]
    for sid in ids:
        shutil.rmtree(config.EVIDENCE_DIR / f"session_{sid}", ignore_errors=True)
    db.execute("DELETE FROM exam_sessions WHERE source='simulated'")
    db.commit()
    return jsonify(removed=len(ids))
