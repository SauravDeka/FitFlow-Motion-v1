"""Pose inference shared by the yoga and meditation live pages."""

import base64
import binascii
import threading
import time
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

from services.meditation.posture import MeditationPostureChecker
from services.yoga.surya_namaskar import SuryaNamaskarTracker

POSE_CONNECTIONS = [
    (11, 12), (11, 13), (13, 15), (12, 14), (14, 16),
    (11, 23), (12, 24), (23, 24),
    (23, 25), (24, 26), (25, 27), (26, 28), (27, 29), (28, 30),
    (29, 31), (30, 32), (27, 31), (28, 32),
]

class PoseEngine:
    """Load MediaPipe once and keep separate posture state for each socket."""

    def __init__(self):
        model_path = Path(__file__).resolve().parents[2] / "ml_models" / "pose_landmarker_full.task"
        if not model_path.is_file():
            raise FileNotFoundError(f"Pose model file is missing: {model_path}")

        base_options = python.BaseOptions(model_asset_path=str(model_path))
        options = vision.PoseLandmarkerOptions(
            base_options=base_options,
            running_mode=vision.RunningMode.VIDEO,
            num_poses=1,
            min_pose_detection_confidence=0.7,
            min_pose_presence_confidence=0.7,
            min_tracking_confidence=0.7,
            output_segmentation_masks=False,
        )
        self._landmarker = vision.PoseLandmarker.create_from_options(options)
        self._lock = threading.RLock()
        self._states = {}
        self._last_timestamp_ms = 0

    def close_session(self, socket_id):
        with self._lock:
            self._states.pop(socket_id, None)

    def process_frame(self, socket_id, data_url, mode):
        if not isinstance(data_url, str) or "," not in data_url:
            raise ValueError("Camera frame was not received in JPEG format.")
        encoded = data_url.split(",", 1)[1]
        if len(encoded) > 900_000:
            raise ValueError("Camera frame is too large. Reduce the preview resolution.")
        try:
            image_bytes = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("Could not decode the camera frame.") from exc

        image_array = np.frombuffer(image_bytes, dtype=np.uint8)
        frame = cv2.imdecode(image_array, cv2.IMREAD_COLOR)
        if frame is None:
            raise ValueError("Could not read the camera image.")
        height, width = frame.shape[:2]
        if width > 640:
            new_height = max(1, int(height * (640 / width)))
            frame = cv2.resize(frame, (640, new_height), interpolation=cv2.INTER_AREA)

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

        with self._lock:
            timestamp_ms = max(int(time.monotonic() * 1000), self._last_timestamp_ms + 1)
            self._last_timestamp_ms = timestamp_ms
            result = self._landmarker.detect_for_video(mp_image, timestamp_ms)
            state = self._states.get(socket_id)
            if state is None or state["mode"] != mode:
                state = self._new_state(mode)
                self._states[socket_id] = state

            if not result.pose_landmarks:
                if mode == "meditation":
                    posture = state["posture"].update(None, timestamp=time.monotonic())
                    message = posture["message"]
                elif mode == "yoga":
                    yoga = state["yoga"].update(None, timestamp=time.monotonic())
                    message = yoga["message"]
                else:
                    message = "Move into view so your body can be tracked."
                response = {"pose_detected": False, "landmarks": [], "message": message}
                if mode == "meditation":
                    response["posture"] = posture
                if mode == "yoga":
                    response["yoga"] = yoga
                return response

            landmarks = result.pose_landmarks[0]
            points = [
                {"x": float(point.x), "y": float(point.y), "visibility": float(getattr(point, "visibility", 1.0) or 0.0)}
                for point in landmarks
            ]

            if mode == "meditation":
                world = result.pose_world_landmarks[0] if result.pose_world_landmarks else None
                posture = state["posture"].update(landmarks, world, timestamp=time.monotonic(), image_size=(width, height))
                return {
                    "pose_detected": True,
                    "landmarks": points,
                    "message": posture["message"],
                    "posture": posture,
                }

            if mode == "yoga":
                world = result.pose_world_landmarks[0] if result.pose_world_landmarks else None
                yoga = state["yoga"].update(landmarks, world, image_size=(width, height), timestamp=time.monotonic())
                return {
                    "pose_detected": True,
                    "landmarks": points,
                    "message": yoga["message"],
                    "yoga": yoga,
                }

    @staticmethod
    def _new_state(mode):
        return {
            "mode": mode,
            "posture": MeditationPostureChecker(),
            "yoga": SuryaNamaskarTracker(),
        }

_engine = None
_engine_lock = threading.Lock()


def get_pose_engine():
    global _engine
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                _engine = PoseEngine()
    return _engine


def close_pose_session(socket_id):
    """Discard one client's counters without loading the model on disconnect."""
    if _engine is not None:
        _engine.close_session(socket_id)
