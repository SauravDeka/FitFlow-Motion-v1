"""Pose-based seated-posture readiness checks for meditation."""

from collections import deque
import math


class MeditationPostureChecker:
    """Confirm a visible, seated, comfortably upright pose is held steadily."""

    MIN_VISIBILITY = 0.55
    MAX_KNEE_ANGLE = 170.0
    MAX_HIP_ANGLE = 170.0
    MAX_TORSO_TILT = 20.0
    MAX_HEAD_OFFSET_RATIO = 0.40
    MAX_SHOULDER_TILT = 15.0
    READY_HOLD_SECONDS = 2.0

    # MediaPipe Pose landmark indices.
    NOSE = 0
    LEFT_EAR, RIGHT_EAR = 7, 8
    LEFT_SHOULDER, RIGHT_SHOULDER = 11, 12
    LEFT_HIP, RIGHT_HIP = 23, 24
    LEFT_KNEE, RIGHT_KNEE = 25, 26
    LEFT_ANKLE, RIGHT_ANKLE = 27, 28

    def __init__(self):
        self._good_since = None
        self._last_good_at = None
        self._history = deque(maxlen=5)

    def reset(self):
        self._good_since = None
        self._last_good_at = None
        self._history.clear()

    def update(self, landmarks, world_landmarks=None, timestamp=None):
        """Return status fields for one frame; `timestamp` is monotonic seconds."""
        now = timestamp if timestamp is not None else 0.0
        if not landmarks or len(landmarks) <= self.RIGHT_HIP:
            self.reset()
            return self._empty_status("Move into the camera frame.")

        # Face and shoulders must be visible. Seated users commonly occlude one
        # or both hip landmarks with crossed legs or loose clothing, so do not
        # reject the frame solely because a hip is under the visibility cutoff.
        required = (self.NOSE, self.LEFT_SHOULDER, self.RIGHT_SHOULDER)
        if any(self._visibility(landmarks[i]) < self.MIN_VISIBILITY for i in required):
            self.reset()
            return self._empty_status(
                "Move back so your face and both shoulders are visible.",
                pose_detected=True,
            )

        points = world_landmarks if world_landmarks and len(world_landmarks) > self.RIGHT_KNEE else landmarks
        l_hip = self._angle(points[self.LEFT_SHOULDER], points[self.LEFT_HIP], points[self.LEFT_KNEE])
        r_hip = self._angle(points[self.RIGHT_SHOULDER], points[self.RIGHT_HIP], points[self.RIGHT_KNEE])

        knees_visible = (
            self._visibility(landmarks[self.LEFT_KNEE]) >= self.MIN_VISIBILITY
            and self._visibility(landmarks[self.RIGHT_KNEE]) >= self.MIN_VISIBILITY
        )
        ankles_visible = (
            self._visibility(landmarks[self.LEFT_ANKLE]) >= self.MIN_VISIBILITY
            and self._visibility(landmarks[self.RIGHT_ANKLE]) >= self.MIN_VISIBILITY
        )
        if knees_visible and ankles_visible:
            l_knee = self._angle(points[self.LEFT_HIP], points[self.LEFT_KNEE], points[self.LEFT_ANKLE])
            r_knee = self._angle(points[self.RIGHT_HIP], points[self.RIGHT_KNEE], points[self.RIGHT_ANKLE])
        else:
            # Crossed legs and camera framing often hide the knees/ankles. Hip flexion
            # remains usable as the seated-pose cue when lower-leg landmarks are occluded.
            l_knee = r_knee = None

        shoulder_mid = self._midpoint(points[self.LEFT_SHOULDER], points[self.RIGHT_SHOULDER])
        hip_mid = self._midpoint(points[self.LEFT_HIP], points[self.RIGHT_HIP])
        torso_tilt = self._tilt_from_vertical(shoulder_mid, hip_mid)

        # Head centering is a left-right image-space check. World-landmark depth
        # puts the nose naturally in front of the shoulders and can falsely report
        # an off-center head even when the user is centered in the camera.
        image_shoulder_mid_x = (
            float(landmarks[self.LEFT_SHOULDER].x) + float(landmarks[self.RIGHT_SHOULDER].x)
        ) / 2
        image_shoulder_width = abs(
            float(landmarks[self.LEFT_SHOULDER].x) - float(landmarks[self.RIGHT_SHOULDER].x)
        )
        head_offset_ratio = abs(float(landmarks[self.NOSE].x) - image_shoulder_mid_x) / max(image_shoulder_width, 1e-6)

        left_shoulder_2d = landmarks[self.LEFT_SHOULDER]
        right_shoulder_2d = landmarks[self.RIGHT_SHOULDER]
        shoulder_dx = abs(float(left_shoulder_2d.x) - float(right_shoulder_2d.x))
        shoulder_dy = abs(float(left_shoulder_2d.y) - float(right_shoulder_2d.y))
        shoulder_tilt = math.degrees(math.atan2(shoulder_dy, max(shoulder_dx, 1e-6)))

        # Smooth noisy estimates from a few adjacent frames before thresholding.
        self._history.append((l_knee, r_knee, l_hip, r_hip, torso_tilt, head_offset_ratio, shoulder_tilt))
        # Average available knee angles independently so ankle occlusion doesn't poison smoothing.
        knee_rows = [row for row in self._history if row[0] is not None and row[1] is not None]
        if knee_rows:
            avg_knees = (
                sum(row[0] for row in knee_rows) / len(knee_rows),
                sum(row[1] for row in knee_rows) / len(knee_rows),
            )
        else:
            avg_knees = (None, None)
        other_rows = [row for row in self._history if row[2] is not None]
        avg_other = [sum(row[i] for row in other_rows) / len(other_rows) for i in range(2, 7)]
        l_knee, r_knee = avg_knees
        l_hip, r_hip, torso_tilt, head_offset_ratio, shoulder_tilt = avg_other

        # Use either side's hip flexion because one side is often hidden in a
        # cross-legged seated pose. If knee/ankle landmarks are reliable, their
        # bend can independently confirm a seated position.
        hips_bent = min(l_hip, r_hip) <= self.MAX_HIP_ANGLE
        knees_bent = (
            l_knee is not None and r_knee is not None
            and l_knee <= self.MAX_KNEE_ANGLE and r_knee <= self.MAX_KNEE_ANGLE
        )
        seated = hips_bent or knees_bent
        upright = torso_tilt <= self.MAX_TORSO_TILT
        head_aligned = head_offset_ratio <= self.MAX_HEAD_OFFSET_RATIO
        shoulders_level = shoulder_tilt <= self.MAX_SHOULDER_TILT
        posture_good = seated and upright and head_aligned and shoulders_level

        if posture_good:
            if self._good_since is None:
                self._good_since = now
            self._last_good_at = now
        elif self._last_good_at is None or now - self._last_good_at > 0.30:
            self._good_since = None
            self._last_good_at = None

        stable_seconds = 0.0 if self._good_since is None else max(0.0, now - self._good_since)
        ready = posture_good and stable_seconds >= self.READY_HOLD_SECONDS

        if ready:
            message = "Seated posture looks steady."
        elif not seated:
            message = "Sit down comfortably, then keep your torso upright."
        elif not upright:
            message = "Gently sit a little taller; stay relaxed, not rigid."
        elif not head_aligned:
            message = "Center your head comfortably over your shoulders."
        elif not shoulders_level:
            message = "Relax and level your shoulders."
        else:
            message = "Hold this comfortable seated position for a moment."

        return {
            "pose_detected": True,
            "landmarks_visible": True,
            "seated": seated,
            "left_knee_angle": round(l_knee) if l_knee is not None else None,
            "right_knee_angle": round(r_knee) if r_knee is not None else None,
            "left_hip_angle": round(l_hip),
            "right_hip_angle": round(r_hip),
            "torso_tilt_degrees": round(torso_tilt, 1),
            "head_offset_ratio": round(head_offset_ratio, 3),
            "shoulder_tilt_degrees": round(shoulder_tilt, 1),
            "upright": upright,
            "head_aligned": head_aligned,
            "shoulders_level": shoulders_level,
            "posture_good": posture_good,
            "stable_seconds": round(stable_seconds, 1),
            "ready": ready,
            "message": message,
        }

    def _empty_status(self, message, pose_detected=False):
        return {
            "pose_detected": pose_detected,
            "landmarks_visible": False,
            "seated": False,
            "upright": False,
            "head_aligned": False,
            "shoulders_level": False,
            "posture_good": False,
            "stable_seconds": 0.0,
            "ready": False,
            "message": message,
        }

    @staticmethod
    def _visibility(point):
        return float(getattr(point, "visibility", 1.0) or 0.0)

    @staticmethod
    def _xyz(point):
        return (float(point.x), float(point.y), float(getattr(point, "z", 0.0) or 0.0))

    @classmethod
    def _midpoint(cls, a, b):
        aa, bb = cls._xyz(a), cls._xyz(b)
        return tuple((aa[i] + bb[i]) / 2 for i in range(3))

    @classmethod
    def _angle(cls, a, b, c):
        aa, bb, cc = cls._xyz(a), cls._xyz(b), cls._xyz(c)
        v1 = tuple(aa[i] - bb[i] for i in range(3))
        v2 = tuple(cc[i] - bb[i] for i in range(3))
        mag1 = math.sqrt(sum(v * v for v in v1))
        mag2 = math.sqrt(sum(v * v for v in v2))
        if mag1 < 1e-8 or mag2 < 1e-8:
            return 180.0
        cosine = sum(v1[i] * v2[i] for i in range(3)) / (mag1 * mag2)
        return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))

    @classmethod
    def _distance(cls, a, b):
        """Measure between MediaPipe landmarks or already-normalized xyz tuples."""
        aa = cls._xyz(a) if hasattr(a, "x") else a
        bb = cls._xyz(b) if hasattr(b, "x") else b
        return math.sqrt(sum((aa[i] - bb[i]) ** 2 for i in range(3)))

    @staticmethod
    def _horizontal_distance(a, b):
        return math.sqrt((a[0] - b[0]) ** 2 + (a[2] - b[2]) ** 2)

    @classmethod
    def _tilt_from_vertical(cls, shoulder_mid, hip_mid):
        dx = shoulder_mid[0] - hip_mid[0]
        dy = shoulder_mid[1] - hip_mid[1]
        dz = shoulder_mid[2] - hip_mid[2]
        return math.degrees(math.atan2(math.sqrt(dx * dx + dz * dz), max(abs(dy), 1e-6)))
