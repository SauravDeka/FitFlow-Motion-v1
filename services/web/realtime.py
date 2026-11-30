import logging
import time

from flask import request, session
from flask_socketio import disconnect

from services.extensions import socketio
from services.coaching.voice_coach import clear_coach_session, queue_coach_voice
from services.persistence.database import add_yoga_round, get_or_create_user
from services.vision.pose_engine import close_pose_session, get_pose_engine

logger = logging.getLogger(__name__)
_meditation_voice_state = {}


def meditation_frame_voice(socket_id, result, now=None):
    """After starting, only sustained total detection loss merits spoken guidance."""
    state = _meditation_voice_state.get(socket_id)
    if not state:
        return ("ongoing_form_check", result["message"]) if not result.get("posture", {}).get("ready") and result.get("message") else None
    now = time.monotonic() if now is None else now
    if result.get("pose_detected") is not False:
        state["missing_since"] = None
        return None
    if state["missing_since"] is None:
        state["missing_since"] = now
    if now - state["missing_since"] < 5 or now - state["last_reminder"] < 30:
        return None
    state["last_reminder"] = now
    return "meditation_out_of_frame", "Please come back into the camera frame so your seated posture can be tracked."



@socketio.on("connect")
def handle_connect(auth=None):
    if not session.get("username") or session.get("session_mode") not in {"meditation", "yoga"}:
        return False


@socketio.on("coach_event")
def handle_coach_event(payload):
    mode = session.get("session_mode")
    if not session.get("username") or mode not in {"meditation", "yoga"}:
        return
    if not isinstance(payload, dict):
        return

    if mode == "meditation":
        allowed_events = {"meditation_ready", "meditation_completed"}
    else:
        allowed_events = {"yoga_started", "surya_step_advanced", "surya_round_completed"}
    event = payload.get("event")
    if mode == "meditation" and event in {"meditation_ready", "meditation_tracking_started"}:
        _meditation_voice_state.setdefault(request.sid, {"missing_since": None, "last_reminder": float("-inf")})
        if event == "meditation_tracking_started":
            return
    if event not in allowed_events:
        return
    queue_coach_voice(
        request.sid,
        mode=mode,
        event=event,
        exercise="Surya Namaskar" if mode == "yoga" else "",
        issue=str(payload.get("issue", ""))[:400],
        cooldown=0,
    )


@socketio.on("video_frame")
def handle_video_frame(payload):
    mode = session.get("session_mode")
    if not session.get("username") or mode not in {"meditation", "yoga"}:
        disconnect()
        return {"error": "Your session expired. Return to the dashboard and start again."}
    if not isinstance(payload, dict):
        return {"error": "Invalid camera frame."}

    try:
        engine = get_pose_engine()
        result = engine.process_frame(
            request.sid,
            payload.get("frame"),
            mode,
        )
        if mode == "yoga":
            yoga = result.get("yoga", {})
            if yoga.get("round_completed"):
                try:
                    user_id = get_or_create_user(session["username"])["id"]
                    report_id = add_yoga_round(
                        user_id,
                        yoga.get("round_elapsed_seconds") or 0,
                        yoga.get("report") or {},
                    )
                    yoga["report_id"] = report_id
                    yoga["round_saved"] = True
                    result["round_saved"] = True
                    result["report_id"] = report_id
                except Exception:
                    yoga["round_saved"] = False
                    result["round_saved"] = False
                    result["history_save_error"] = True
                    logger.exception("Could not save Surya Namaskar round for socket %s", request.sid)
                queue_coach_voice(
                    request.sid,
                    mode=mode,
                    event="surya_round_completed",
                    exercise="Surya Namaskar",
                    issue="All 12 Surya Namaskar postures are complete and the round has ended. Say that clearly, then invite one comfortable breath. Do not announce another posture.",
                    fallback_text="That completes all twelve Surya Namaskar postures. Take one comfortable breath; your round is complete.",
                    cooldown=0,
                )
            elif yoga.get("step_advanced"):
                queue_coach_voice(
                    request.sid,
                    mode=mode,
                    event="surya_step_advanced",
                    exercise="Surya Namaskar",
                    issue=(
                        f"Step {yoga.get('completed_step')} is complete. "
                        f"The next movement is step {yoga.get('step')}, {yoga.get('step_label') or yoga.get('step_name')}. "
                        f"Say that transition naturally, then teach the next movement with this exact guidance: {yoga.get('cue')}"
                    ),
                    fallback_text=(
                        f"Step {yoga.get('completed_step')} is complete. Next is step {yoga.get('step')}, "
                        f"{yoga.get('step_label') or yoga.get('step_name')}. {yoga.get('cue')}"
                    ),
                    cooldown=0,
                )
            elif (
                not yoga.get("awaiting_transition")
                and yoga.get("assessment", {}).get("pose_status") == "not_matched"
                and yoga.get("assessment", {}).get("tracking_status") == "clear"
                and any(check.get("status") == "adjust" for check in yoga.get("assessment", {}).get("checks", []))
                and yoga.get("message")
            ):
                queue_coach_voice(
                    request.sid,
                    mode=mode,
                    event="surya_form_correction",
                    exercise="Surya Namaskar",
                    issue=yoga["message"],
                )
        elif mode == "meditation":
            cue = meditation_frame_voice(request.sid, result)
            if cue:
                queue_coach_voice(request.sid, mode=mode, event=cue[0],
                                  exercise="Meditation", issue=cue[1], cooldown=15)
        return result
    except (ValueError, FileNotFoundError) as exc:
        return {"error": str(exc)}
    except Exception:
        logger.exception("Pose tracking failed for socket %s", request.sid)
        return {"error": "Pose tracking had a problem. Stop and restart the camera."}


@socketio.on("disconnect")
def handle_disconnect(reason=None):
    _meditation_voice_state.pop(request.sid, None)
    try:
        close_pose_session(request.sid)
        clear_coach_session(request.sid)
    except Exception:
        # The model may never have been initialized if tracking was not started.
        pass

