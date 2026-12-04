"""Frame generators for the Test Lab and automated tests.

IMPORTANT: these generate *input frames* only (a public-domain NASA portrait composited onto a
static background). The frames are then pushed through the real OpenCV pipeline and rule engine, so
every detection result is genuinely computed. Events produced this way are stored with
source='simulated' and are kept apart from real webcam events.
"""
import cv2
import numpy as np

from .. import config

W, H = 640, 480
STEP_S = 0.8     # simulated seconds between frames (matches the browser capture interval)

_cache = {}


def _head():
    if "head" not in _cache:
        img = cv2.imread(str(config.SAMPLES_DIR / "astronaut_source.png"))
        if img is None:
            raise RuntimeError("data/samples/astronaut_source.png is missing")
        crop = img[10:340, 70:400]                       # head and shoulders
        _cache["head"] = cv2.resize(crop, None, fx=1.15, fy=1.15, interpolation=cv2.INTER_CUBIC)
    return _cache["head"]


def _background():
    if "bg" not in _cache:
        rng = np.random.RandomState(7)
        base = np.full((H, W, 3), (168, 160, 150), np.uint8)
        tex = cv2.resize(rng.randint(-12, 12, (24, 32), dtype=np.int16).astype(np.float32), (W, H), interpolation=cv2.INTER_CUBIC)
        _cache["bg"] = np.clip(base.astype(np.float32) + tex[..., None], 0, 255).astype(np.uint8)
    return _cache["bg"].copy()


def _paste(canvas, img, cx, cy):
    h, w = img.shape[:2]
    x0, y0 = int(cx - w / 2), int(cy - h / 2)
    xs, ys = max(0, x0), max(0, y0)
    xe, ye = min(W, x0 + w), min(H, y0 + h)
    if xe > xs and ye > ys:
        canvas[ys:ye, xs:xe] = img[ys - y0:ye - y0, xs - x0:xe - x0]
    return canvas


def frame(positions=(), scale=1.0, jitter=0):
    """positions: list of (centre_x, centre_y) pixel positions of heads."""
    c = _background()
    head = _head()
    if scale != 1.0:
        head = cv2.resize(head, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    for (x, y) in positions:
        _paste(c, head, x + jitter, y)
    return c


CENTER = (320, 250)


def _one(n):
    return [(frame([CENTER], jitter=(i % 2)), STEP_S) for i in range(n)]


def sc_one_person():
    return _one(8)


def sc_no_person():
    return [(frame([]), STEP_S) for _ in range(30)]   # 24 s of empty frames


def sc_two_people():
    return _one(3) + [(frame([(190, 250), (450, 250)], scale=0.85), STEP_S) for _ in range(6)]


def sc_moves_away():
    # student slides to the left edge of the frame and stays there
    return _one(3) + [(frame([(95, 250)]), STEP_S) for _ in range(10)]


def sc_repeated_head():
    seq = []
    for _ in range(5):
        seq += [(frame([CENTER]), STEP_S)] * 3 + [(frame([(95, 250)]), STEP_S)] * 3
    return seq


def sc_motion():
    pos = [(150, 250), (490, 250), (150, 300), (490, 200)]
    return _one(2) + [(frame([pos[i % 4]]), STEP_S) for i in range(10)]


SCENARIOS = {
    "one_person": ("One person in front of the camera", "Normal baseline. No events expected.", sc_one_person),
    "no_person": ("No person in front of the camera", "Empty scene for ~24 s. Expect No Face Detected, then Student Absent.", sc_no_person),
    "two_people": ("Two people in front of the camera", "A second face appears. Expect Multiple Faces Detected.", sc_two_people),
    "moves_away": ("Student moves toward the frame edge", "Face sits at the left edge. Expect Head Away From Screen.", sc_moves_away),
    "repeated_head": ("Repeated head movement", "Face alternates centre/edge. Expect Repeated Head Movement.", sc_repeated_head),
    "motion": ("Significant movement in frame", "Large jumps between frames. Expect Excessive Motion.", sc_motion),
}
