"""Webcam posture and movement estimates for seated meditation.

Chang et al. (2012), doi:10.3390/s121217620, motivates observing movement
over time. Our image displacement measurements and thresholds are engineering
settings, not the paper's accelerometer index or validated meditation standards.
"""
from collections import deque
import math
import time
from types import SimpleNamespace


class MeditationPostureChecker:
    MIN_VISIBILITY = 0.55
    MAX_KNEE_ANGLE = 170.0
    MAX_HIP_ANGLE = 170.0
    MAX_TORSO_TILT = 20.0
    MAX_HEAD_OFFSET_RATIO = 0.40
    MAX_SHOULDER_TILT = 15.0
    READY_HOLD_SECONDS = 2.0
    SMOOTH_SECONDS = 0.5
    MAX_FRAME_GAP = 0.6
    CALIBRATION_SECONDS = 3.0
    MOVEMENT_WINDOW_SECONDS = 0.8
    MOVEMENT_LIMIT = 0.04  # Fraction of calibrated image torso length.
    DRIFT_LIMIT = 0.12
    MOVEMENT_HOLD_SECONDS = 0.6

    NOSE = 0
    LEFT_EAR, RIGHT_EAR = 7, 8
    LEFT_SHOULDER, RIGHT_SHOULDER = 11, 12
    LEFT_HIP, RIGHT_HIP = 23, 24
    LEFT_KNEE, RIGHT_KNEE = 25, 26
    LEFT_ANKLE, RIGHT_ANKLE = 27, 28

    def __init__(self):
        self.reset()

    def reset(self):
        self._history = deque()
        self._motion = deque()
        self._calibration = deque()
        self._baseline = None
        self._scale = None
        self._motion_limit = self.MOVEMENT_LIMIT
        self._last_at = None
        self._good_since = None
        self._movement_since = None
        self._moving = False

    def update(self, landmarks, world_landmarks=None, timestamp=None, image_size=None):
        now = time.monotonic() if timestamp is None else float(timestamp)
        if self._last_at is not None and not 0 < now - self._last_at <= self.MAX_FRAME_GAP:
            self.reset()
        self._last_at = now
        if not landmarks or len(landmarks) <= self.RIGHT_ANKLE:
            return self._unavailable("Move into view so your seated posture can be tracked.")

        required = (self.NOSE, self.LEFT_SHOULDER, self.RIGHT_SHOULDER, self.LEFT_HIP, self.RIGHT_HIP)
        if not self._visible(landmarks, required):
            return self._unavailable("Keep your face, shoulders and hips visible.", True)

        width, height = image_size or (1, 1)
        if width <= 0 or height <= 0:
            return self._unavailable("Waiting for a usable camera frame.", True)
        aspect = float(width) / height
        # Coordinates in units of image height, so x and y share the same scale.
        image_points = [
            SimpleNamespace(x=float(p.x) * aspect, y=float(p.y), z=0.0)
            for p in landmarks
        ]
        use_world = bool(world_landmarks) and len(world_landmarks) > self.RIGHT_ANKLE
        points = world_landmarks if use_world else image_points
        hips, knees = [], []
        for shoulder, hip, knee, ankle in ((11, 23, 25, 27), (12, 24, 26, 28)):
            hips.append(self._joint_angle(landmarks, points, (shoulder, hip, knee)))
            knees.append(self._joint_angle(landmarks, points, (hip, knee, ankle)))
        if all(value is None for value in hips):
            return self._unavailable("Keep at least one hip and knee clearly in view.", True)

        shoulder_mid = self._midpoint(points[11], points[12])
        hip_mid = self._midpoint(points[23], points[24])
        if self._distance(shoulder_mid, hip_mid) < 1e-6:
            return self._unavailable("Move back so your torso is clearly visible.", True)
        torso_tilt = self._tilt_from_vertical(shoulder_mid, hip_mid)
        image_shoulder_mid = self._midpoint(image_points[11], image_points[12])
        image_hip_mid = self._midpoint(image_points[23], image_points[24])
        shoulder_dx = abs(image_points[11].x - image_points[12].x)
        shoulder_dy = abs(image_points[11].y - image_points[12].y)
        torso_length = self._distance(image_shoulder_mid, image_hip_mid)
        if shoulder_dx < 0.02 or torso_length < 0.03:
            return self._unavailable("Face the camera with your upper body clearly visible.", True)
        head_offset = abs(image_points[0].x - image_shoulder_mid[0]) / shoulder_dx
        shoulder_tilt = math.degrees(math.atan2(shoulder_dy, shoulder_dx))
        current = (*knees, *hips, torso_tilt, head_offset, shoulder_tilt)
        if any(value is not None and not math.isfinite(value) for value in current):
            return self._unavailable("Waiting for reliable body landmarks.", True)
        self._history.append((now, current))
        while self._history and now - self._history[0][0] > self.SMOOTH_SECONDS:
            self._history.popleft()
        # Missing measurements remain unavailable even if older frames had them.
        averaged = []
        for i, value in enumerate(current):
            samples = [row[i] for _, row in self._history if row[i] is not None]
            averaged.append(sum(samples) / len(samples) if value is not None else None)
        l_knee, r_knee, l_hip, r_hip, torso_tilt, head_offset, shoulder_tilt = averaged
        hips_bent = any(value is not None and value <= self.MAX_HIP_ANGLE for value in (l_hip, r_hip))
        knees_bent = all(value is not None and value <= self.MAX_KNEE_ANGLE for value in (l_knee, r_knee))
        seated = hips_bent or knees_bent
        upright = torso_tilt <= self.MAX_TORSO_TILT
        head_aligned = head_offset <= self.MAX_HEAD_OFFSET_RATIO
        shoulders_level = shoulder_tilt <= self.MAX_SHOULDER_TILT
        alignment_good = seated and upright and head_aligned and shoulders_level

        position = (*image_shoulder_mid[:2], *image_hip_mid[:2])
        motion = self._track_motion(now, position, torso_length, alignment_good)
        posture_good = alignment_good and motion["body_stable"] is True
        if posture_good:
            if self._good_since is None:
                self._good_since = now
        else:
            self._good_since = None
        held = 0.0 if self._good_since is None else now - self._good_since
        if not seated:
            message = "Sit comfortably with a visible bend at your hips or knees."
        elif not upright:
            message = "Gently sit a little taller while staying relaxed."
        elif not head_aligned:
            message = "Center your head comfortably over your shoulders."
        elif not shoulders_level:
            message = "Relax and level your shoulders."
        elif not motion["baseline_ready"]:
            message = "Sit comfortably and hold still while the camera learns your starting position."
        elif motion["body_stable"] is False:
            message = "Movement detected. Settle comfortably when you are ready."
        else:
            message = "Seated posture looks steady."
        return {
            "pose_detected": True, "landmarks_visible": True,
            "seated": seated, "upright": upright, "head_aligned": head_aligned,
            "shoulders_level": shoulders_level, "posture_good": posture_good,
            "left_knee_angle": round(l_knee) if l_knee is not None else None,
            "right_knee_angle": round(r_knee) if r_knee is not None else None,
            "left_hip_angle": round(l_hip) if l_hip is not None else None,
            "right_hip_angle": round(r_hip) if r_hip is not None else None,
            "torso_tilt_degrees": round(torso_tilt, 1),
            "shoulder_tilt_degrees": round(shoulder_tilt, 1),
            "head_offset_ratio": round(head_offset, 3),
            "stable_seconds": round(held, 1),
            "ready": posture_good and held >= self.READY_HOLD_SECONDS,
            "message": message, **motion,
        }

    def _track_motion(self, now, position, scale, alignment_good):
        if self._baseline is None:
            if not alignment_good:
                self._calibration.clear()
            else:
                self._calibration.append((now, position))
                reference = self._calibration[0][1]
                if self._position_distance(position, reference) / scale > self.MOVEMENT_LIMIT:
                    self._calibration.clear()
                    self._calibration.append((now, position))
                elapsed = now - self._calibration[0][0]
                if elapsed >= self.CALIBRATION_SECONDS:
                    samples = [value for _, value in self._calibration]
                    self._baseline = tuple(sum(p[i] for p in samples) / len(samples) for i in range(4))
                    self._scale = scale
                    jitter = max(self._position_distance(p, self._baseline) / scale for p in samples)
                    self._motion_limit = max(self.MOVEMENT_LIMIT, min(0.06, jitter * 3))
                    self._calibration.clear()
            if self._baseline is None:
                return {"baseline_ready": False, "body_stable": None, "movement_ratio": None, "baseline_drift_ratio": None}

        self._motion.append((now, position))
        while self._motion and now - self._motion[0][0] > self.MOVEMENT_WINDOW_SECONDS:
            self._motion.popleft()
        movement = max(self._position_distance(position, old) for _, old in self._motion) / self._scale
        drift = self._position_distance(position, self._baseline) / self._scale
        excessive = movement > self._motion_limit or drift > self.DRIFT_LIMIT
        if excessive:
            if self._movement_since is None:
                self._movement_since = now
            self._moving = now - self._movement_since >= self.MOVEMENT_HOLD_SECONDS
        else:
            self._movement_since = None
            self._moving = False
        return {
            "baseline_ready": True, "body_stable": not self._moving,
            "movement_ratio": round(movement, 4), "baseline_drift_ratio": round(drift, 4),
        }

    def _unavailable(self, message, detected=False):
        self.reset()
        return {
            "pose_detected": detected, "landmarks_visible": False,
            "seated": None, "upright": None, "head_aligned": None,
            "shoulders_level": None, "body_stable": None, "baseline_ready": False,
            "posture_good": False, "stable_seconds": 0.0, "ready": False,
            "movement_ratio": None, "baseline_drift_ratio": None, "message": message,
        }

    @classmethod
    def _visible(cls, landmarks, indices):
        return all(
            math.isfinite(float(getattr(landmarks[i], "visibility", 0.0) or 0.0))
            and float(getattr(landmarks[i], "visibility", 0.0) or 0.0) >= cls.MIN_VISIBILITY
            and all(math.isfinite(float(getattr(landmarks[i], axis))) for axis in ("x", "y"))
            for i in indices
        )

    @classmethod
    def _joint_angle(cls, landmarks, points, indices):
        if not cls._visible(landmarks, indices):
            return None
        return cls._angle(*(points[i] for i in indices))

    @staticmethod
    def _xyz(point):
        return float(point.x), float(point.y), float(getattr(point, "z", 0.0) or 0.0)

    @classmethod
    def _midpoint(cls, a, b):
        aa, bb = cls._xyz(a), cls._xyz(b)
        return tuple((aa[i] + bb[i]) / 2 for i in range(3))

    @staticmethod
    def _distance(a, b):
        return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))

    @classmethod
    def _position_distance(cls, a, b):
        return max(cls._distance(a[:2], b[:2]), cls._distance(a[2:], b[2:]))

    @classmethod
    def _angle(cls, a, b, c):
        aa, bb, cc = cls._xyz(a), cls._xyz(b), cls._xyz(c)
        v1 = tuple(aa[i] - bb[i] for i in range(3))
        v2 = tuple(cc[i] - bb[i] for i in range(3))
        mag1, mag2 = math.sqrt(sum(v*v for v in v1)), math.sqrt(sum(v*v for v in v2))
        if not math.isfinite(mag1 * mag2) or mag1 * mag2 < 1e-8:
            return None
        cosine = sum(v1[i] * v2[i] for i in range(3)) / (mag1 * mag2)
        return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))

    @staticmethod
    def _tilt_from_vertical(shoulder_mid, hip_mid):
        dx, dy, dz = (shoulder_mid[i] - hip_mid[i] for i in range(3))
        return math.degrees(math.atan2(math.sqrt(dx*dx + dz*dz), max(abs(dy), 1e-6)))
