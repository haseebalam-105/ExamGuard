"""Per-session monitoring: runs the DIP pipeline + rule engine and persists events and evidence."""
import json
import logging
import threading
import time

import cv2
import numpy as np

from .. import config
from ..database import now_str, load_settings
from ..image_processing import FrameAnalyzer, EventRuleEngine
from . import evidence

log = logging.getLogger("examguard")


class SessionMonitor:
    def __init__(self, session_id, exam_id, student_id, source, settings):
        self.session_id, self.exam_id, self.student_id, self.source = session_id, exam_id, student_id, source
        self.analyzer = FrameAnalyzer(settings)
        self.engine = EventRuleEngine(settings)
        self.lock = threading.Lock()
        self.preview = None          # latest annotated JPEG bytes for the teacher's live view
        self.result = None
        self.status = "normal"
        self.cond = {}
        self.last_seen = None        # time.monotonic of last frame
        self.last_seen_wall = None
        self.frames = 0
        self.recent_events = []      # last few (id, time, label, severity)


class Registry:
    def __init__(self):
        self._m = {}
        self._lock = threading.Lock()

    def get(self, session_id):
        return self._m.get(session_id)

    def get_or_create(self, conn, session_id):
        with self._lock:
            m = self._m.get(session_id)
            if m is None:
                row = conn.execute("SELECT exam_id,student_id,source FROM exam_sessions WHERE id=?", (session_id,)).fetchone()
                if row is None:
                    return None
                m = SessionMonitor(session_id, row["exam_id"], row["student_id"], row["source"], load_settings(conn))
                self._m[session_id] = m
            return m

    def remove(self, session_id):
        with self._lock:
            self._m.pop(session_id, None)


registry = Registry()


def decode_jpeg(data: bytes):
    arr = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None or img.size == 0:
        raise ValueError("Frame is not a valid image")
    return img


def _preview(frame, r, status):
    h, w = frame.shape[:2]
    img = cv2.resize(frame, (480, int(h * 480 / w)), interpolation=cv2.INTER_AREA) if w > 480 else frame.copy()
    ih, iw = img.shape[:2]
    colour = {"normal": (90, 160, 60), "warning": (50, 160, 210), "suspicious": (77, 77, 196)}[status]
    for (x, y, bw, bh) in r["motion_boxes"]:
        cv2.rectangle(img, (int(x * iw), int(y * ih)), (int((x + bw) * iw), int((y + bh) * ih)), (200, 140, 40), 1)
    for (x, y, bw, bh) in r["faces"]:
        cv2.rectangle(img, (int(x * iw), int(y * ih)), (int((x + bw) * iw), int((y + bh) * ih)), colour, 2)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 65])
    return buf.tobytes() if ok else None


def log_event(conn, mon, ev, frame, r):
    """Insert an event and its evidence. Evidence failure never blocks the event itself."""
    metrics = {k: r[k] for k in ("face_count", "pose", "motion_pct", "brightness", "face_center")}
    cur = conn.execute(
        "INSERT INTO suspicious_events (session_id,exam_id,student_id,event_type,label,severity,detail,metrics_json,source,occurred_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (mon.session_id, mon.exam_id, mon.student_id, ev["type"], ev["label"], ev["severity"], ev["detail"],
         json.dumps(metrics), mon.source, now_str()))
    event_id = cur.lastrowid
    ev_ok = True
    try:
        raw, ann, w, h = evidence.save_evidence(frame, r, mon.session_id, ev["type"], ev["label"], ev["severity"])
        conn.execute("INSERT INTO evidence_screenshots (event_id,file_path,annotated_path,width,height,created_at) VALUES (?,?,?,?,?,?)",
                     (event_id, raw, ann, w, h, now_str()))
    except Exception:       # noqa: BLE001 - keep the event even if the disk write fails
        log.exception("evidence write failed for event %s", event_id)
        ev_ok = False
    conn.commit()
    return event_id, ev_ok


def process_frame(conn, mon, frame, now=None):
    """Run one frame through the pipeline. `now` may be injected (tests / test lab)."""
    with mon.lock:
        t = time.monotonic() if now is None else now
        r = mon.analyzer.analyze(frame)
        events, status, cond = mon.engine.update(r, t)
        mon.result, mon.status, mon.cond = r, status, cond
        mon.frames += 1
        if now is None:
            mon.last_seen, mon.last_seen_wall = time.monotonic(), now_str()
        mon.preview = _preview(frame, r, status)
        logged, warnings = [], []
        for ev in events:
            try:
                eid, ev_ok = log_event(conn, mon, ev, frame, r)
                logged.append({"id": eid, **ev})
                mon.recent_events.insert(0, {"id": eid, "time": now_str(), "label": ev["label"], "severity": ev["severity"]})
                mon.recent_events[:] = mon.recent_events[:8]
                if not ev_ok:
                    warnings.append("Evidence screenshot could not be saved")
            except Exception:   # noqa: BLE001
                log.exception("event write failed")
                warnings.append("Event could not be saved")
        if now is None:
            try:
                conn.execute("UPDATE exam_sessions SET last_frame_at=?, frames_processed=frames_processed+1 WHERE id=?",
                             (now_str(), mon.session_id))
                conn.commit()
            except Exception:   # noqa: BLE001
                log.exception("session heartbeat write failed")
        return {
            "face_count": r["face_count"], "faces": r["faces"], "pose": r["pose"],
            "motion_pct": r["motion_pct"], "motion_boxes": r["motion_boxes"], "brightness": r["brightness"],
            "processing_ms": r["processing_ms"], "status": status, "conditions": cond,
            "new_events": logged, "warnings": warnings,
        }


def run_scenario(conn, session_id, frames_with_dt):
    """Feed generated frames through the real pipeline using simulated time (no sleeping)."""
    mon = SessionMonitor(session_id, *conn.execute(
        "SELECT exam_id,student_id,source FROM exam_sessions WHERE id=?", (session_id,)).fetchone(), load_settings(conn))
    t, out = 0.0, []
    for frame, dt in frames_with_dt:
        t += dt
        res = process_frame(conn, mon, frame, now=t)
        out.extend(res["new_events"])
    return out, mon.frames


def finalize_session(conn, session_id, status="submitted"):
    reg = registry.get(session_id)
    total = conn.execute("SELECT COUNT(*) FROM questions q JOIN exam_sessions s ON s.exam_id=q.exam_id WHERE s.id=?", (session_id,)).fetchone()[0]
    score = conn.execute(
        "SELECT COUNT(*) FROM answers a JOIN questions q ON q.id=a.question_id WHERE a.session_id=? AND a.selected_option=q.correct_option",
        (session_id,)).fetchone()[0]
    conn.execute("UPDATE exam_sessions SET status=?, ended_at=?, score=?, total_questions=? WHERE id=? AND status IN ('ready','in_progress')",
                 (status, now_str(), score, total, session_id))
    conn.commit()
    registry.remove(session_id)
    return score, total
