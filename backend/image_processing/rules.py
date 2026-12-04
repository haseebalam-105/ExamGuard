"""Rule engine: converts per-frame measurements into events (grace periods, cooldowns, status).

The engine is a pure state machine driven by (measurements, timestamp) so it can be unit tested with
real analysed frames and an injected clock.
"""
from collections import deque

from .. import config

# key: (label, severity)
EVENT_TYPES = {
    "NO_FACE":        ("No Face Detected", "medium"),
    "STUDENT_ABSENT": ("Student Absent", "high"),
    "MULTIPLE_FACES": ("Multiple Faces Detected", "high"),
    "HEAD_AWAY":      ("Head Away From Screen", "medium"),
    "REPEATED_HEAD":  ("Repeated Head Movement", "medium"),
    "EXCESSIVE_MOTION": ("Excessive Motion", "low"),
}


class EventRuleEngine:
    def __init__(self, settings=None):
        s = dict(config.DEFAULT_DETECTION)
        s.update(settings or {})
        self.s = s
        self.no_face_since = None
        self.multi_since = None
        self.away_since = None
        self.motion_since = None
        self.moves = deque()
        self._stable_away = False
        self._pending_away = None
        self._pending_count = 0
        self.last_fired = {}
        self.last_event_at = None
        self.counts = {k: 0 for k in EVENT_TYPES}

    # -- helpers ---------------------------------------------------------------------------
    def _fire(self, key, now, detail, out):
        last = self.last_fired.get(key)
        cd = self.s["cooldown_s"] * (2 if key == "STUDENT_ABSENT" else 1)
        if last is not None and now - last < cd:
            return
        self.last_fired[key] = now
        self.last_event_at = now
        self.counts[key] += 1
        label, sev = EVENT_TYPES[key]
        out.append({"type": key, "label": label, "severity": sev, "detail": detail})

    def _debounced_away(self, away_now):
        """Require 2 consecutive agreeing readings before the 'away' flag flips (reduces flicker)."""
        if away_now == self._stable_away:
            self._pending_away, self._pending_count = None, 0
            return self._stable_away, False
        if self._pending_away == away_now:
            self._pending_count += 1
        else:
            self._pending_away, self._pending_count = away_now, 1
        if self._pending_count >= 2:
            self._stable_away = away_now
            self._pending_away, self._pending_count = None, 0
            return self._stable_away, True
        return self._stable_away, False

    # -- main entry -------------------------------------------------------------------------
    def update(self, r, now):
        s, events = self.s, []
        count, pose = r["face_count"], r["pose"]
        turned = pose.startswith("turned")

        # Absence / no face
        if count == 0 and not turned:
            if self.no_face_since is None:
                self.no_face_since = now
            d = now - self.no_face_since
            if d >= s["no_face_grace_s"]:
                self._fire("NO_FACE", now, f"No face visible for {d:.0f}s.", events)
            if d >= s["absence_s"]:
                self._fire("STUDENT_ABSENT", now, f"No face visible for {d:.0f}s (threshold {s['absence_s']:.0f}s).", events)
        else:
            self.no_face_since = None

        # Multiple faces
        if count > 1:
            if self.multi_since is None:
                self.multi_since = now
            d = now - self.multi_since
            if d >= s["multi_face_s"]:
                self._fire("MULTIPLE_FACES", now, f"{count} faces visible for {d:.1f}s.", events)
        else:
            self.multi_since = None

        # Head position (only when exactly the student is present or head is turned)
        away_now = pose in ("left", "right", "up", "down") or turned
        was_away = self._stable_away
        stable_away, flipped = self._debounced_away(away_now)
        if flipped and stable_away and not was_away:
            self.moves.append(now)
        while self.moves and now - self.moves[0] > s["repeat_window_s"]:
            self.moves.popleft()
        if stable_away:
            if self.away_since is None:
                self.away_since = now
            d = now - self.away_since
            if d >= s["head_away_s"]:
                where = pose.replace("_", " ") if pose != "none" else "away"
                self._fire("HEAD_AWAY", now, f"Head position '{where}' for {d:.0f}s (frame-based estimate, not eye-gaze).", events)
        else:
            self.away_since = None
        if len(self.moves) >= s["repeat_moves"]:
            self._fire("REPEATED_HEAD", now, f"{len(self.moves)} movements toward the frame edge within {s['repeat_window_s']:.0f}s.", events)
            self.moves.clear()

        # Motion
        if r["motion_pct"] >= s["motion_pct"]:
            if self.motion_since is None:
                self.motion_since = now
            d = now - self.motion_since
            if d >= s["motion_sustain_s"]:
                self._fire("EXCESSIVE_MOTION", now, f"{r['motion_pct']:.1f}% of the frame changed (threshold {s['motion_pct']:.1f}%).", events)
        else:
            self.motion_since = None

        # Status indicator
        recent = self.last_event_at is not None and now - self.last_event_at < config.SUSPICIOUS_HOLD_S
        active = any(t is not None for t in (self.no_face_since, self.multi_since, self.away_since, self.motion_since)) \
            or stable_away or count > 1 or (count == 0 and not turned)
        status = "suspicious" if recent else ("warning" if active else "normal")

        cond = {
            "no_face_s": round(now - self.no_face_since, 1) if self.no_face_since is not None else 0,
            "multi_face_s": round(now - self.multi_since, 1) if self.multi_since is not None else 0,
            "head_away_s": round(now - self.away_since, 1) if self.away_since is not None else 0,
            "motion_s": round(now - self.motion_since, 1) if self.motion_since is not None else 0,
            "recent_head_moves": len(self.moves),
        }
        return events, status, cond
