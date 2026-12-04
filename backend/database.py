"""SQLite access, schema and demo seed data."""
import json
import sqlite3
from datetime import datetime

from flask import g
from werkzeug.security import generate_password_hash

from . import config

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  full_name TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'teacher',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS examinations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  instructions TEXT NOT NULL DEFAULT '',
  duration_minutes INTEGER NOT NULL CHECK (duration_minutes > 0),
  access_code TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed')),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS students (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  student_no TEXT NOT NULL UNIQUE,
  full_name TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exam_participants (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  exam_id INTEGER NOT NULL REFERENCES examinations(id) ON DELETE CASCADE,
  student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
  joined_at TEXT NOT NULL,
  UNIQUE (exam_id, student_id)
);
CREATE TABLE IF NOT EXISTS questions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  exam_id INTEGER NOT NULL REFERENCES examinations(id) ON DELETE CASCADE,
  position INTEGER NOT NULL DEFAULT 0,
  text TEXT NOT NULL,
  option_a TEXT NOT NULL, option_b TEXT NOT NULL, option_c TEXT NOT NULL, option_d TEXT NOT NULL,
  correct_option TEXT NOT NULL CHECK (correct_option IN ('A','B','C','D'))
);
CREATE TABLE IF NOT EXISTS exam_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  exam_id INTEGER NOT NULL REFERENCES examinations(id) ON DELETE CASCADE,
  student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
  participant_id INTEGER NOT NULL REFERENCES exam_participants(id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'ready' CHECK (status IN ('ready','in_progress','submitted','expired')),
  source TEXT NOT NULL DEFAULT 'webcam' CHECK (source IN ('webcam','simulated')),
  created_at TEXT NOT NULL,
  started_at TEXT,
  ended_at TEXT,
  last_frame_at TEXT,
  frames_processed INTEGER NOT NULL DEFAULT 0,
  score INTEGER,
  total_questions INTEGER
);
CREATE TABLE IF NOT EXISTS answers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER NOT NULL REFERENCES exam_sessions(id) ON DELETE CASCADE,
  question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  selected_option TEXT NOT NULL CHECK (selected_option IN ('A','B','C','D')),
  answered_at TEXT NOT NULL,
  UNIQUE (session_id, question_id)
);
CREATE TABLE IF NOT EXISTS suspicious_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER NOT NULL REFERENCES exam_sessions(id) ON DELETE CASCADE,
  exam_id INTEGER NOT NULL REFERENCES examinations(id) ON DELETE CASCADE,
  student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
  event_type TEXT NOT NULL,
  label TEXT NOT NULL,
  severity TEXT NOT NULL CHECK (severity IN ('low','medium','high')),
  detail TEXT,
  metrics_json TEXT,
  source TEXT NOT NULL DEFAULT 'webcam' CHECK (source IN ('webcam','simulated')),
  occurred_at TEXT NOT NULL,
  review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending','cleared','flagged')),
  review_note TEXT,
  reviewed_at TEXT,
  reviewed_by INTEGER REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS evidence_screenshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id INTEGER NOT NULL REFERENCES suspicious_events(id) ON DELETE CASCADE,
  file_path TEXT NOT NULL,
  annotated_path TEXT,
  width INTEGER, height INTEGER,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_events_session ON suspicious_events(session_id);
CREATE INDEX IF NOT EXISTS idx_events_exam ON suspicious_events(exam_id);
CREATE INDEX IF NOT EXISTS idx_sessions_exam ON exam_sessions(exam_id);
"""

SAMPLE_QUESTIONS = [
    ("Which operation converts a colour image into a single-channel intensity image?",
     "Thresholding", "Grayscale conversion", "Histogram equalisation", "Dilation", "B"),
    ("What is the main purpose of Gaussian blur before frame differencing?",
     "Increase image resolution", "Detect edges", "Suppress sensor noise", "Convert to binary", "C"),
    ("Frame differencing detects motion by computing...",
     "The absolute difference between consecutive frames", "The sum of all pixel values",
     "A Fourier transform of one frame", "The colour histogram of a frame", "A"),
    ("Which morphological operation removes small isolated white specks from a binary image?",
     "Dilation", "Closing", "Opening", "Gradient", "C"),
    ("A Haar Cascade classifier is mainly used for...",
     "Object detection such as faces", "Image compression", "Colour correction", "Image resizing", "A"),
    ("In a thresholded binary image, pixels above the threshold typically become...",
     "0 (black)", "255 (white)", "The mean grey level", "Random values", "B"),
]


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect():
    conn = sqlite3.connect(str(config.DB_PATH), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(seed=True):
    conn = connect()
    conn.executescript(SCHEMA)
    if seed and conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        t = config.DEMO_TEACHER
        cur = conn.execute("INSERT INTO users (username,password_hash,full_name,role,created_at) VALUES (?,?,?,?,?)",
                           (t["username"], generate_password_hash(t["password"]), t["full_name"], "teacher", now_str()))
        cur = conn.execute(
            "INSERT INTO examinations (title,instructions,duration_minutes,access_code,status,created_by,created_at) VALUES (?,?,?,?,?,?,?)",
            ("Digital Image Processing - Demo Quiz",
             "Sit in front of the camera with your face clearly visible and well lit.\n"
             "Stay alone in the room and keep your face inside the camera frame.\n"
             "Your webcam is analysed during the exam. Unusual events are logged for the teacher to review.\n"
             "Answer every question, then press Submit exam.",
             15, config.DEMO_EXAM_CODE, "open", cur.lastrowid, now_str()))
        eid = cur.lastrowid
        for i, q in enumerate(SAMPLE_QUESTIONS, 1):
            conn.execute("INSERT INTO questions (exam_id,position,text,option_a,option_b,option_c,option_d,correct_option) VALUES (?,?,?,?,?,?,?,?)",
                         (eid, i, *q))
        conn.commit()
    conn.commit()
    conn.close()


def load_settings(conn):
    s = dict(config.DEFAULT_DETECTION)
    for row in conn.execute("SELECT key,value FROM settings"):
        if row["key"] in s:
            try:
                s[row["key"]] = json.loads(row["value"])
            except ValueError:
                pass
    return s
