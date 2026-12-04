"""Digital Image Processing pipeline for one webcam stream.

Pipeline per frame (see DIP_ALGORITHMS.md):
  resize -> grayscale -> Gaussian blur -> histogram equalisation -> Haar face detection
  (frontal, then profile fallback) -> ROI/position analysis
  grayscale -> Gaussian blur -> absdiff with previous frame -> threshold -> morphology -> contours
  -> % of changed pixels (frame differencing / motion detection)
"""
import time
import cv2
import numpy as np

from .. import config


def _iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    union = aw * ah + bw * bh - inter
    return inter / union if union else 0.0


class FaceDetector:
    """OpenCV Haar Cascade face detector (frontal + profile fallback)."""

    _frontal = None
    _profile = None

    def __init__(self, scale=config.FACE_SCALE_FACTOR, min_neighbors=6, min_size=config.FACE_MIN_SIZE):
        if FaceDetector._frontal is None:
            f = config.CASCADE_DIR / "haarcascade_frontalface_default.xml"
            p = config.CASCADE_DIR / "haarcascade_profileface.xml"
            FaceDetector._frontal = cv2.CascadeClassifier(str(f))
            FaceDetector._profile = cv2.CascadeClassifier(str(p))
            if FaceDetector._frontal.empty():
                raise RuntimeError(f"Could not load Haar cascade: {f}")
        self.scale, self.min_neighbors, self.min_size = scale, min_neighbors, min_size

    # Cascades are not guaranteed thread-safe; one analyzer is used by one session at a time
    # (guarded by a lock in services.monitor), but several sessions run concurrently, so each
    # call works on its own copy of the image and the classifier objects are only read.
    def detect_frontal(self, gray):
        boxes = self._frontal.detectMultiScale(
            gray, scaleFactor=self.scale, minNeighbors=self.min_neighbors,
            minSize=(self.min_size, self.min_size))
        return self._dedupe([tuple(int(v) for v in b) for b in boxes])

    def detect_profile(self, gray):
        """Return 'left'/'right' (direction of the face in the *image*) or None."""
        if FaceDetector._profile.empty():
            return None
        kw = dict(scaleFactor=self.scale, minNeighbors=max(self.min_neighbors, 5),
                  minSize=(self.min_size, self.min_size))
        if len(FaceDetector._profile.detectMultiScale(gray, **kw)):
            return "right"           # cascade is trained on faces looking to image-right
        if len(FaceDetector._profile.detectMultiScale(cv2.flip(gray, 1), **kw)):
            return "left"
        return None

    @staticmethod
    def _dedupe(boxes):
        boxes = sorted(boxes, key=lambda b: b[2] * b[3], reverse=True)
        keep = []
        for b in boxes:
            if all(_iou(b, k) < 0.35 for k in keep):
                keep.append(b)
        return keep


class MotionDetector:
    """Frame differencing motion detector."""

    def __init__(self, pixel_threshold=25, min_area_pct=0.15):
        self.pixel_threshold = pixel_threshold
        self.min_area_pct = min_area_pct
        self.prev = None
        self.prev_brightness = None
        self.kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))

    def process(self, blurred_gray):
        h, w = blurred_gray.shape
        out = {"pct": 0.0, "boxes": [], "lighting_change": False, "ready": self.prev is not None}
        brightness = float(blurred_gray.mean())
        if self.prev is None:
            self.prev, self.prev_brightness = blurred_gray, brightness
            return out
        # A sudden global brightness jump (camera auto-exposure) is not "movement".
        if abs(brightness - self.prev_brightness) > 20:
            out["lighting_change"] = True
            self.prev, self.prev_brightness = blurred_gray, brightness
            return out
        diff = cv2.absdiff(self.prev, blurred_gray)                                # frame differencing
        _, mask = cv2.threshold(diff, self.pixel_threshold, 255, cv2.THRESH_BINARY)  # thresholding
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, self.kernel)                  # remove speckle noise
        mask = cv2.dilate(mask, self.kernel, iterations=2)                          # join nearby regions
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        min_area = h * w * self.min_area_pct / 100.0
        changed = 0.0
        boxes = []
        for c in contours:
            a = cv2.contourArea(c)
            if a >= min_area:
                changed += a
                x, y, bw, bh = cv2.boundingRect(c)
                boxes.append([x / w, y / h, bw / w, bh / h])
        out["pct"] = round(min(100.0, changed / (h * w) * 100.0), 2)
        out["boxes"] = boxes
        self.prev, self.prev_brightness = blurred_gray, brightness
        return out


class FrameAnalyzer:
    """Stateful analyser for one student's stream (keeps previous frame for motion)."""

    def __init__(self, settings=None):
        s = dict(config.DEFAULT_DETECTION)
        s.update(settings or {})
        self.s = s
        self.faces = FaceDetector(min_neighbors=int(s["face_min_neighbors"]))
        self.motion = MotionDetector(pixel_threshold=int(s["pixel_threshold"]))
        self._cx = self._cy = None      # smoothed face centre (EMA)

    def reset_state(self):
        self.motion.prev = None
        self._cx = self._cy = None

    def analyze(self, frame_bgr):
        t0 = time.perf_counter()
        H0, W0 = frame_bgr.shape[:2]
        scale = config.ANALYSIS_WIDTH / float(W0) if W0 > config.ANALYSIS_WIDTH else 1.0
        small = cv2.resize(frame_bgr, (int(W0 * scale), int(H0 * scale)), interpolation=cv2.INTER_AREA) if scale != 1.0 else frame_bgr
        h, w = small.shape[:2]

        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)                 # 1. grayscale
        face_gray = cv2.GaussianBlur(gray, (3, 3), 0)                   # 2. light blur (noise)
        face_gray = cv2.equalizeHist(face_gray)                         # 3. contrast normalisation
        boxes = self.faces.detect_frontal(face_gray)                    # 4. Haar cascade

        profile = None
        if not boxes:
            profile = self.faces.detect_profile(face_gray)

        motion_gray = cv2.GaussianBlur(gray, (15, 15), 0)               # stronger blur for differencing
        motion = self.motion.process(motion_gray)

        faces_norm = [[x / w, y / h, bw / w, bh / h] for (x, y, bw, bh) in boxes]

        # ROI / position analysis: where is the (largest) face relative to the frame?
        pose, cx, cy, size = "none", None, None, None
        if len(boxes) > 1:
            # With several faces "which one is the student" is ambiguous, so head position is not judged;
            # the multiple-faces rule handles this situation.
            pose = "multiple"
            self._cx = self._cy = None
        elif boxes:
            x, y, bw, bh = boxes[0]
            rx, ry = (x + bw / 2) / w, (y + bh / 2) / h
            a = 0.5   # exponential moving average smooths jitter of the detector
            self._cx = rx if self._cx is None else a * rx + (1 - a) * self._cx
            self._cy = ry if self._cy is None else a * ry + (1 - a) * self._cy
            cx, cy, size = self._cx, self._cy, bw / w
            m, my = self.s["edge_margin"], self.s["edge_margin_y"]
            if cx < m:
                pose = "left"
            elif cx > 1 - m:
                pose = "right"
            elif cy < my:
                pose = "up"
            elif cy > 1 - my:
                pose = "down"
            else:
                pose = "center"
        elif profile:
            pose = "turned_" + profile
            self._cx = self._cy = None
        else:
            self._cx = self._cy = None

        return {
            "face_count": len(boxes),
            "faces": faces_norm,
            "pose": pose,
            "face_center": [round(cx, 3), round(cy, 3)] if cx is not None else None,
            "face_size": round(size, 3) if size else None,
            "profile": profile,
            "motion_pct": motion["pct"],
            "motion_boxes": motion["boxes"],
            "motion_ready": motion["ready"],
            "lighting_change": motion["lighting_change"],
            "brightness": round(float(gray.mean()), 1),
            "analysis_size": [w, h],
            "processing_ms": round((time.perf_counter() - t0) * 1000, 1),
        }
