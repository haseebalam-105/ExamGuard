"""ExamGuard configuration.

All detection thresholds live in DEFAULT_DETECTION. The teacher can override them from the
Settings page; overrides are stored in the SQLite `settings` table and merged over these defaults.
"""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("EXAMGUARD_DATA", BASE_DIR / "data"))
EVIDENCE_DIR = DATA_DIR / "evidence"
SAMPLES_DIR = BASE_DIR / "data" / "samples"
DB_PATH = Path(os.environ.get("EXAMGUARD_DB", DATA_DIR / "examguard.db"))
FRONTEND_DIR = BASE_DIR / "frontend"
CASCADE_DIR = Path(__file__).resolve().parent / "image_processing" / "cascades"

DATA_DIR.mkdir(parents=True, exist_ok=True)
EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)


def _secret_key() -> str:
    env = os.environ.get("EXAMGUARD_SECRET")
    if env:
        return env
    f = DATA_DIR / ".secret_key"
    if not f.exists():
        f.write_text(secrets.token_hex(32))
    return f.read_text().strip()


SECRET_KEY = _secret_key()
MAX_FRAME_BYTES = 1_500_000          # reject absurdly large uploads
MIN_FRAME_GAP_S = 0.25               # server-side throttle per session
STALE_AFTER_S = 15                   # no frame for this long => teacher sees "Disconnected"
SUBMIT_GRACE_S = 15                  # answers/frames accepted this long after timer ends

DEMO_TEACHER = {"username": "teacher", "password": "Teacher@123", "full_name": "Demo Teacher"}
DEMO_EXAM_CODE = "DIP101"

# key -> (default, label, unit, minimum, maximum, step, help)
DETECTION_META = [
    ("no_face_grace_s", 5.0, "No-face grace period", "s", 1, 60, 0.5,
     "Seconds without any face before a 'No Face Detected' event is logged."),
    ("absence_s", 20.0, "Student absence period", "s", 5, 300, 1,
     "Seconds without any face before a 'Student Absent' event is logged."),
    ("multi_face_s", 2.0, "Multiple faces persistence", "s", 0.5, 30, 0.5,
     "How long two or more faces must stay visible before an event is logged."),
    ("head_away_s", 4.0, "Head away duration", "s", 1, 60, 0.5,
     "How long the face must stay near the edge of the frame (or turned) before an event is logged."),
    ("edge_margin", 0.28, "Horizontal edge margin", "fraction", 0.1, 0.45, 0.01,
     "Face centre closer than this fraction to the left/right frame border counts as 'away'."),
    ("edge_margin_y", 0.22, "Vertical edge margin", "fraction", 0.05, 0.45, 0.01,
     "Face centre closer than this fraction to the top/bottom border counts as 'away'."),
    ("repeat_moves", 4, "Repeated movements", "count", 2, 20, 1,
     "Number of centre-to-edge head movements within the window that counts as repeated movement."),
    ("repeat_window_s", 30.0, "Repeated-movement window", "s", 5, 180, 1,
     "Time window in which repeated head movements are counted."),
    ("motion_pct", 12.0, "Motion threshold", "% of pixels", 1, 80, 0.5,
     "Percentage of the frame that must change between frames to count as significant motion."),
    ("motion_sustain_s", 1.5, "Motion duration", "s", 0.5, 20, 0.5,
     "Significant motion must persist this long before an event is logged."),
    ("pixel_threshold", 25, "Pixel difference threshold", "0-255", 5, 100, 1,
     "Minimum grey-level change for a pixel to count as 'changed' in frame differencing."),
    ("cooldown_s", 30.0, "Event cooldown", "s", 5, 600, 1,
     "Minimum seconds between two events of the same type for the same student."),
    ("face_min_neighbors", 6, "Haar min neighbours", "count", 2, 12, 1,
     "Higher = fewer false face detections but more missed faces."),
]
DEFAULT_DETECTION = {k: d for k, d, *_ in DETECTION_META}
# Fixed (non-teacher) analysis parameters
ANALYSIS_WIDTH = 320       # frames are down-scaled to this width before processing
FACE_SCALE_FACTOR = 1.1
FACE_MIN_SIZE = 36         # pixels at ANALYSIS_WIDTH
SUSPICIOUS_HOLD_S = 8      # status stays 'suspicious' this long after an event

# Browser-side capture parameters (sent to the student page)
CLIENT_CAPTURE = {"width": 640, "height": 480, "interval_ms": 800, "jpeg_quality": 0.65}
