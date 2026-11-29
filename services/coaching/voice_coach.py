"""Socket.IO adapter for the Streamlit project's queued voice pipeline."""

import logging
import base64
import os
import threading
import time

from groq import Groq

from services.coaching.llm import LLMCoach
from services.coaching.tts import TextToSpeech
from services.coaching.voice_pipeline import VoicePipeline
from services.extensions import socketio
from services.meditation.guidance import COMPLETE_CUE, START_CUE

logger = logging.getLogger(__name__)
MAJOR_EVENTS = {"workout_started", "set_completed", "workout_completed", "yoga_started", "surya_step_advanced", "surya_round_completed"}
FORM_CONFIRMATION_SAMPLES = 3
FORM_ISSUE_REPEAT_SECONDS = 15


class VoiceCoach:
    """Keep each socket's original LLM/TTS history and serialize its audio queue."""

    def __init__(self):
        self._lock = threading.RLock()
        self._sessions = {}

    def _get_state(self, socket_id):
        with self._lock:
            state = self._sessions.get(socket_id)
            if state:
                return state

            api_key = os.environ.get("GROQ_API_KEY", "").strip()
            pipeline = None
            if api_key:
                groq_client = Groq(api_key=api_key)
                tts = TextToSpeech()
                pipeline = VoicePipeline(LLMCoach(groq_client), tts)
            else:
                tts = TextToSpeech()

            state = {
                "pipeline": pipeline,
                "tts": tts,
                "busy": False,
                "active_event": None,
                "queue": [],
                "issue_candidate": None,
                "issue_candidate_samples": 0,
                "last_issue_signature": None,
                "last_issue_at": 0.0,
                "meditation_attempt_at": 0.0,
                "yoga_correction_at": 0.0,
            }
            self._sessions[socket_id] = state
            return state

    def queue(self, socket_id, *, mode, event, exercise="", metrics=None, issue="", cooldown=None, fallback_text=""):
        state = self._get_state(socket_id)
        metrics = dict(metrics or {})
        pipeline = state["pipeline"]

        if mode == "meditation" and event in {"meditation_ready", "meditation_completed"}:
            return self._enqueue(socket_id, state, {
                "mode": mode, "event": event, "exercise": "Meditation", "metrics": {},
                "fixed_text": START_CUE if event == "meditation_ready" else COMPLETE_CUE,
            })

        if mode == "yoga" and event == "surya_form_correction":
            # These cues come from measured, failed posture checks. Do not ask
            # the LLM to infer or invent an error; speak the confirmed cue only.
            message = issue or metrics.get("issue", "")
            if not message:
                return False
            now = time.time()
            with self._lock:
                if now - state["yoga_correction_at"] < 12:
                    return False
                state["yoga_correction_at"] = now
            return self._enqueue(socket_id, state, {
                "mode": mode, "event": event, "exercise": exercise or "Surya Namaskar",
                "metrics": {}, "fixed_text": message,
            })
        if mode == "yoga" and event not in {"yoga_started", "surya_step_advanced", "surya_round_completed"}:
            return False

        if mode == "meditation" and event == "meditation_out_of_frame":
            return self._enqueue(socket_id, state, {
                "mode": mode, "event": event, "exercise": "Meditation", "metrics": {},
                "fixed_text": "Please come back into the camera frame so your seated posture can be tracked.",
            })

        if mode == "meditation":
            message = issue or metrics.get("issue", "")
            if not message:
                return False
            now = time.time()
            interval = 15 if cooldown is None else max(15, cooldown)
            with self._lock:
                if now - state["meditation_attempt_at"] < interval:
                    return False
                state["meditation_attempt_at"] = now
            event = "ongoing_form_check"
            exercise = "Meditation"
            metrics = {"issue": f"Meditation posture correction: {message}"}

            # As in Streamlit, posture guidance still speaks if Groq is not configured.
            if pipeline is None:
                return self._enqueue(socket_id, state, {
                    "mode": mode, "event": event, "exercise": exercise,
                    "metrics": metrics, "fixed_text": message,
                })

        if pipeline is None:
            if fallback_text:
                return self._enqueue(socket_id, state, {
                    "mode": mode, "event": event, "exercise": exercise,
                    "metrics": metrics, "fixed_text": fallback_text,
                })
            return False

        if issue and "issue" not in metrics:
            metrics["issue"] = issue
        item_fallback = fallback_text or ""
        if mode == "workout":
            if not self._confirm_workout_issue(state, pipeline, event, exercise, metrics):
                return False

        issue_signature = None
        if event not in MAJOR_EVENTS:
            detected_issue = pipeline._find_form_issue(exercise, metrics)
            if detected_issue:
                issue_signature = (exercise, detected_issue)
        return self._enqueue(socket_id, state, {
            "mode": mode,
            "event": event,
            "exercise": exercise,
            "metrics": metrics,
            "issue_signature": issue_signature,
            "fallback_text": item_fallback,
        })

    @staticmethod
    def _confirm_workout_issue(state, pipeline, event, exercise, metrics):
        if event in MAJOR_EVENTS:
            return True

        issue = pipeline._find_form_issue(exercise, metrics)
        if not issue:
            last_issue = state["last_issue_signature"]
            if last_issue and last_issue[0] == exercise:
                state["last_issue_signature"] = None
                state["last_issue_at"] = 0.0
            state["issue_candidate"] = None
            state["issue_candidate_samples"] = 0
            return False

        signature = (exercise, issue)
        if state["issue_candidate"] != signature:
            state["issue_candidate"] = signature
            state["issue_candidate_samples"] = 1
            return False

        state["issue_candidate_samples"] += 1
        if state["issue_candidate_samples"] < FORM_CONFIRMATION_SAMPLES:
            return False
        if (
            state["last_issue_signature"] == signature
            and time.time() - state["last_issue_at"] < FORM_ISSUE_REPEAT_SECONDS
        ):
            return False
        return time.time() - pipeline.last_spoken_at >= 5

    def _enqueue(self, socket_id, state, item):
        should_start = False
        event = item["event"]
        with self._lock:
            if state["active_event"] == event or any(queued["event"] == event for queued in state["queue"]):
                return False
            is_major = event in MAJOR_EVENTS
            if not is_major and (
                state["active_event"] in MAJOR_EVENTS
                or any(queued["event"] in MAJOR_EVENTS for queued in state["queue"])
            ):
                return False
            state["queue"].append(item)
            if not state["busy"]:
                state["busy"] = True
                should_start = True

        if should_start:
            socketio.start_background_task(self._drain, socket_id)
        return True

    def _drain(self, socket_id):
        while True:
            with self._lock:
                state = self._sessions.get(socket_id)
                if state is None:
                    return
                if not state["queue"]:
                    state["active_event"] = None
                    state["busy"] = False
                    return
                item = state["queue"].pop(0)
                state["active_event"] = item["event"]

            try:
                result = self._speak_item(state, item)
                if result:
                    audio, spoken_text = result
                    socketio.emit(
                        "coach_voice",
                        {
                            "text": spoken_text,
                            "event": item["event"],
                            "audio": self._encode_audio(audio),
                            "content_type": state["tts"].content_type,
                        },
                        to=socket_id,
                    )
                    signature = item.get("issue_signature")
                    if signature:
                        with self._lock:
                            state["last_issue_signature"] = signature
                            state["last_issue_at"] = time.time()
            except Exception:
                logger.exception("Coach voice failed for socket %s", socket_id)
                fallback = item.get("fixed_text") or item.get("fallback_text") or item.get("metrics", {}).get("issue") or self._fallback(item)
                socketio.emit("coach_voice", {"text": fallback, "audio": "", "event": item["event"]}, to=socket_id)
            finally:
                with self._lock:
                    current = self._sessions.get(socket_id)
                    if current:
                        current["active_event"] = None

    @staticmethod
    def _encode_audio(audio):
        return base64.b64encode(audio).decode("ascii") if audio else ""

    @staticmethod
    def _fallback(item):
        return {
            "workout_started": "Let's begin. Move with control and focus on your form.",
            "set_completed": "Great work finishing that set. Take a short breath, then continue.",
            "workout_completed": "Excellent work completing your workout. Take a moment to recover.",
            "yoga_started": "We’ll move through twelve Surya Namaskar postures. Follow each cue at a comfortable pace.",
            "surya_step_advanced": "Good. Move smoothly into the next posture and keep your breathing comfortable.",
            "surya_round_completed": "You completed a full Surya Namaskar round. Breathe steadily before continuing.",
        }.get(item["event"], "Keep moving with control and listen to your body.")

    @staticmethod
    def _speak_item(state, item):
        if "fixed_text" in item:
            return state["tts"].speak(item["fixed_text"]), item["fixed_text"]

        result = state["pipeline"].process_event(
            item["event"], item["exercise"], item["metrics"]
        )
        return result

    def clear_session(self, socket_id):
        with self._lock:
            self._sessions.pop(socket_id, None)


_coach = VoiceCoach()


def queue_coach_voice(socket_id, **kwargs):
    return _coach.queue(socket_id, **kwargs)


def clear_coach_session(socket_id):
    _coach.clear_session(socket_id)
