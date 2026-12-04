"""End-to-end tests. Real JPEG frames are POSTed to the real Flask endpoints, decoded and analysed by
OpenCV, and the results are checked in SQLite and on disk.   Run:  python tests/run_tests.py
Uses a throw-away data folder, so the demo database is untouched."""
import json, os, sys, tempfile, time
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="examguard_test_")
os.environ["EXAMGUARD_DATA"] = TMP
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2
from backend import config
from backend.app import create_app
from backend.database import connect
from backend.services import scenarios as sc

app = create_app()
PASS = FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1; print(f"  PASS  {name}")
    else:
        FAIL += 1; print(f"  FAIL  {name} {extra}")


def jpeg(frame, q=65):
    return cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()


def send(client, frames, gap=0.4):
    out = []
    for f in frames:
        r = client.post("/api/student/frame", data=jpeg(f), content_type="image/jpeg")
        out.append(r.get_json()); time.sleep(gap)
    return out


def new_student(no, name, code=config.DEMO_EXAM_CODE):
    c = app.test_client()
    r = c.post("/api/student/join", json={"name": name, "student_id": no, "code": code})
    return c, r


db = connect()
# fast thresholds so the real-time HTTP tests are short (rules are the same code path)
fast = {"no_face_grace_s": 1, "absence_s": 3, "multi_face_s": 1, "head_away_s": 1.5, "motion_sustain_s": 0.5, "cooldown_s": 5, "repeat_moves": 99}
for k, v in fast.items():
    db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, json.dumps(v)))
db.commit()

print("Teacher login")
t = app.test_client()
check("protected page redirects when signed out", t.get("/teacher").status_code == 302)
check("protected API returns 401", t.get("/api/dashboard").status_code == 401)
check("wrong password rejected", b"incorrect" in t.post("/teacher/login", data={"username": "teacher", "password": "x"}).data)
r = t.post("/teacher/login", data={"username": "teacher", "password": config.DEMO_TEACHER["password"]})
check("valid login redirects to dashboard", r.status_code == 302)
for p in ("/teacher", "/teacher/exams", "/teacher/live", "/teacher/events", "/teacher/reports", "/teacher/settings", "/teacher/testlab", "/teacher/exams/1"):
    check(f"page {p} renders", t.get(p).status_code == 200)

print("Student join / camera check")
c, r = new_student("S1", "Test Student", "WRONG1")
check("invalid access code rejected", r.status_code == 404 and "not valid" in r.get_json()["error"])
c, r = new_student("", "x")
check("missing fields rejected", r.status_code == 400)
c, r = new_student("S-100", "Ayesha Khan")
check("valid join", r.status_code == 200)
st = c.get("/api/student/state").get_json()
check("state returns exam and capture config", st["exam"]["title"] and st["capture"]["interval_ms"] > 0 and st["status"] == "ready")
check("frames rejected before the exam starts", c.post("/api/student/frame", data=jpeg(sc.frame([sc.CENTER])), content_type="image/jpeg").status_code == 409)
chk = c.post("/api/student/camera-check", data=jpeg(sc.frame([sc.CENTER])), content_type="image/jpeg").get_json()
check("camera check: one face accepted", chk["ok"] and chk["face_count"] == 1, chk)
chk = c.post("/api/student/camera-check", data=jpeg(sc.frame([])), content_type="image/jpeg").get_json()
check("camera check: empty scene refused", not chk["ok"] and chk["face_count"] == 0)
check("camera check: garbage rejected", c.post("/api/student/camera-check", data=b"not an image", content_type="image/jpeg").status_code == 400)
check("camera check stored nothing", db.execute("SELECT COUNT(*) FROM suspicious_events").fetchone()[0] == 0)

print("Scenario 1: one person")
check("start exam", c.post("/api/student/start", json={}).status_code == 200)
res = send(c, [sc.frame([sc.CENTER], jitter=i % 2) for i in range(6)])
check("face count = 1 on every frame", all(r.get("face_count") == 1 for r in res if not r.get("throttled")), [r.get("face_count") for r in res])
check("status normal, no events", res[-1]["status"] == "normal" and res[-1]["events_total"] == 0, res[-1])
check("bounding box returned and plausible", 0 < res[-1]["faces"][0][2] < 0.5)
check("processing time is reasonable (<500ms)", res[-1]["processing_ms"] < 500, res[-1]["processing_ms"])

print("Scenario 2: no person / absence")
res = send(c, [sc.frame([]) for _ in range(12)])
types = {e["type"] for r in res for e in r.get("new_events", [])}
check("No Face Detected logged after grace period", "NO_FACE" in types, types)
check("Student Absent logged after absence period", "STUDENT_ABSENT" in types, types)
check("status turned suspicious", any(r["status"] == "suspicious" for r in res))

print("Scenario 3: two people")
send(c, [sc.frame([sc.CENTER]) for _ in range(2)])
res = send(c, [sc.frame([(190, 250), (450, 250)], scale=0.85) for _ in range(7)])
check("two faces counted", any(r["face_count"] == 2 for r in res))
check("Multiple Faces Detected logged", any(e["type"] == "MULTIPLE_FACES" for r in res for e in r["new_events"]))
check("head position not judged while two faces are visible", all(r["pose"] == "multiple" for r in res if r["face_count"] == 2) and not any(e["type"] == "HEAD_AWAY" for r in res for e in r["new_events"]))

print("Scenario 4: student moves away (head position)")
send(c, [sc.frame([sc.CENTER]) for _ in range(3)])
res = send(c, [sc.frame([(95, 250)]) for _ in range(9)])
check("pose reported as left edge", any(r["pose"] == "left" for r in res), [r["pose"] for r in res])
check("Head Away event logged", any(e["type"] == "HEAD_AWAY" for r in res for e in r["new_events"]))

print("Scenario 5: significant motion")
pos = [(150, 250), (490, 250), (150, 300), (490, 200)]
send(c, [sc.frame([sc.CENTER]) for _ in range(2)])
res = send(c, [sc.frame([pos[i % 4]]) for i in range(8)])
check("motion percentage computed (>12%)", max(r["motion_pct"] for r in res) > 12, max(r["motion_pct"] for r in res))
check("Excessive Motion event logged", any(e["type"] == "EXCESSIVE_MOTION" for r in res for e in r["new_events"]))

print("Cooldown")
n_motion = db.execute("SELECT COUNT(*) FROM suspicious_events WHERE event_type='EXCESSIVE_MOTION'").fetchone()[0]
check("no event is logged every frame (cooldown works)", n_motion <= 2, n_motion)

print("Live monitoring (teacher)")
sid = db.execute("SELECT id FROM exam_sessions WHERE source='webcam'").fetchone()[0]
live = t.get("/api/live").get_json()["sessions"]
check("session appears in live list", any(s["id"] == sid for s in live))
d = t.get(f"/api/live/{sid}").get_json()
check("live detail has timeline and counters", d["events_total"] >= 4 and len(d["timeline"]) >= 4)
fr = t.get(f"/api/live/{sid}/frame")
im = cv2.imdecode(__import__("numpy").frombuffer(fr.data, "uint8"), 1)
check("live preview is a decodable JPEG", fr.status_code == 200 and im is not None and im.shape[1] == 480)

print("Evidence")
evs = db.execute("SELECT e.id, e.session_id, e.exam_id, e.student_id, v.file_path, v.annotated_path FROM suspicious_events e JOIN evidence_screenshots v ON v.event_id=e.id").fetchall()
total_ev = db.execute("SELECT COUNT(*) FROM suspicious_events").fetchone()[0]
check("every event has an evidence record", len(evs) == total_ev and total_ev >= 5, (len(evs), total_ev))
check("raw and annotated files exist on disk", all((config.EVIDENCE_DIR / e["file_path"]).is_file() and (config.EVIDENCE_DIR / e["annotated_path"]).is_file() for e in evs))
raw = cv2.imread(str(config.EVIDENCE_DIR / evs[0]["file_path"]))
check("evidence is a full-size captured frame (640 wide)", raw is not None and raw.shape[1] == 640)
check("events linked to the correct session/student/exam", all(e["session_id"] == sid and e["exam_id"] == 1 for e in evs))
r = t.get(f"/evidence/{evs[0]['id']}/annotated")
check("teacher can fetch evidence image", r.status_code == 200 and r.mimetype == "image/jpeg")
check("evidence requires teacher login", app.test_client().get(f"/evidence/{evs[0]['id']}/raw").status_code == 401)
os.remove(config.EVIDENCE_DIR / evs[-1]["annotated_path"])
check("missing evidence file returns 404 (UI shows message)", t.get(f"/evidence/{evs[-1]['id']}/annotated").status_code == 404)
check("path traversal blocked", t.get("/evidence/1/..%2f..%2fexamguard.db").status_code == 404)

print("Answers and submission")
qs = c.get("/api/student/questions").get_json()
check("questions hide the correct answer", "correct_option" not in qs["questions"][0])
for q in qs["questions"][:3]:
    c.post("/api/student/answer", json={"question_id": q["id"], "option": "B"})
check("invalid answer rejected", c.post("/api/student/answer", json={"question_id": 1, "option": "Z"}).status_code == 400)
sub = c.post("/api/student/submit", json={}).get_json()
check("submission confirmation", sub["ok"] and sub["answered"] == 3 and sub["reference"].startswith("EG-"), sub)
check("session closed in DB with score", db.execute("SELECT status, score IS NOT NULL FROM exam_sessions WHERE id=?", (sid,)).fetchone()[:] == ("submitted", 1))
check("frames rejected after submission", c.post("/api/student/frame", data=jpeg(sc.frame([sc.CENTER])), content_type="image/jpeg").status_code == 409)
c2, r = new_student("S-100", "Ayesha Khan")
check("cannot re-enter a submitted exam", r.status_code == 409)
check("monitor state released", __import__("backend.services.monitor", fromlist=["registry"]).registry.get(sid) is None)

print("Timer expiry")
c3, _ = new_student("S-200", "Late Student")
c3.post("/api/student/start", json={})
db.execute("UPDATE exam_sessions SET started_at=datetime('now','localtime','-2 hours') WHERE student_id=(SELECT id FROM students WHERE student_no='S-200')"); db.commit()
r = c3.post("/api/student/frame", data=jpeg(sc.frame([sc.CENTER])), content_type="image/jpeg")
check("frame after time limit -> 410 and auto-submitted", r.status_code == 410 and db.execute("SELECT status FROM exam_sessions WHERE student_id=(SELECT id FROM students WHERE student_no='S-200')").fetchone()[0] == "expired")

print("Closed exam")
t.post("/api/exams/1/status", json={"status": "closed"})
check("closed exam refuses new students", new_student("S-300", "Another")[1].status_code == 403)
t.post("/api/exams/1/status", json={"status": "open"})

print("Test lab (real pipeline on generated frames; stored as simulated)")
before = db.execute("SELECT COUNT(*) FROM suspicious_events WHERE source='webcam'").fetchone()[0]
for key, want in {"one_person": set(), "no_person": {"NO_FACE", "STUDENT_ABSENT"}, "two_people": {"MULTIPLE_FACES"}, "moves_away": {"HEAD_AWAY"}, "repeated_head": {"REPEATED_HEAD"}, "motion": {"EXCESSIVE_MOTION"}}.items():
    for k in ("no_face_grace_s", "absence_s", "multi_face_s", "head_away_s", "motion_sustain_s", "cooldown_s", "repeat_moves"):
        db.execute("DELETE FROM settings WHERE key=?", (k,))
    db.commit()
    r = t.post("/api/testlab/run", json={"scenario": key, "exam_id": 1}).get_json()
    got = {e["type"] for e in r["events"]}
    check(f"scenario {key}: {sorted(got) or 'no events'}", got == want, (got, want))
check("simulated events do not change webcam totals", db.execute("SELECT COUNT(*) FROM suspicious_events WHERE source='webcam'").fetchone()[0] == before)
check("simulated events are tagged", db.execute("SELECT COUNT(*) FROM suspicious_events WHERE source='simulated'").fetchone()[0] >= 6)

print("Reports (database-driven)")
rep = t.get("/api/reports").get_json()
real_events = db.execute("SELECT COUNT(*) FROM suspicious_events WHERE source='webcam'").fetchone()[0]
check("report total equals DB count", rep["totals"]["events"] == real_events, (rep["totals"], real_events))
check("events by type sum to total", sum(x["n"] for x in rep["by_type"]) == real_events)
check("student summary sums to total", sum(x["n"] for x in rep["by_student"]) == real_events)
rep2 = t.get("/api/reports?simulated=1").get_json()
check("including simulated raises total", rep2["totals"]["events"] > real_events)
check("filter by event type", all(e["event_type"] == "HEAD_AWAY" for e in t.get("/api/events?type=HEAD_AWAY").get_json()["events"]))
check("CSV export", t.get("/api/reports/export.csv").data.startswith(b"event_id,"))
sr = t.get(f"/teacher/sessions/{sid}/report")
check("session report page renders with events", sr.status_code == 200 and b"Recorded events" in sr.data)
ev_id = t.get("/api/events").get_json()["events"][0]["id"]
check("review status update", t.post(f"/api/events/{ev_id}/review", json={"status": "flagged", "note": "check"}).status_code == 200
      and db.execute("SELECT review_status FROM suspicious_events WHERE id=?", (ev_id,)).fetchone()[0] == "flagged")
check("invalid review status rejected", t.post(f"/api/events/{ev_id}/review", json={"status": "guilty"}).status_code == 400)

print("Exam management / settings")
r = t.post("/api/exams", json={"title": "Quiz 2", "duration_minutes": 10, "instructions": "Rule one"}).get_json()
check("create exam generates access code", len(r["access_code"]) == 6)
check("invalid duration rejected", t.post("/api/exams", json={"title": "x", "duration_minutes": 0}).status_code == 400)
check("add question", t.post(f"/api/exams/{r['id']}/questions", json={"text": "Q?", "a": "1", "b": "2", "c": "3", "d": "4", "correct": "C"}).status_code == 200)
check("settings out of range rejected", t.post("/api/settings", json={"motion_pct": 999}).status_code == 400)
check("settings saved", t.post("/api/settings", json={"motion_pct": 20}).status_code == 200 and any(s["value"] == 20 for s in t.get("/api/settings").get_json()["settings"] if s["key"] == "motion_pct"))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
