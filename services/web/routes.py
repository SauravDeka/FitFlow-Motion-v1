import os
from functools import lru_cache
from services.coaching.tts import TextToSpeech

from flask import Blueprint, Response, flash, jsonify, redirect, render_template, request, session, url_for
from services.persistence.database import (
    add_meditation_session,
    get_or_create_user,
    get_users_exercises,
    get_users_meditation_sessions,
    get_users_yoga_reports,
    get_users_yoga_sessions,
    get_meditation_report,
    get_yoga_report,
)
from services.reports.yoga_pdf import build_yoga_report_pdf
from services.reports.meditation_pdf import build_meditation_report_pdf

web_bp = Blueprint("web", __name__)

EXERCISES = ["Squats", "Push-ups", "Shoulder Press", "Biceps Curls (Dumbbell)", "Lunges"]
SET_OPTIONS = [2, 3, 4]
REP_OPTIONS = [8, 10, 12]
DURATION_OPTIONS = [3, 5, 10, 15, 20]
MUSIC_TRACKS = {
    "No music": None,
    "Deep Meditation 1": "Deep Meditation (1).mp3",
    "Deep Meditation 2": "Deep Meditation (2).mp3",
    "Rain Sounds": "Rain Sounds .mp3",
}
MUSIC_OPTIONS = list(MUSIC_TRACKS)
MUSIC_ALIASES = {
    "Calm ambient": "Deep Meditation 1",
    "Rain sounds": "Rain Sounds",
    "Soft instrumental": "Deep Meditation 2",
}
WORKOUT_DEFAULT = {"exercise": "Squats", "sets": 3, "reps": 10}
MEDITATION_DEFAULT = {"duration": 10, "music": "No music"}
MEDITATION_ADVICE = {
    "seated": "Sit with your hips and knees comfortably bent.",
    "upright": "Sit a little taller while keeping your shoulders relaxed.",
    "head_aligned": "Bring your head gently over the center of your shoulders.",
    "shoulders_level": "Relax both shoulders and keep them level.",
    "body_stable": "Body movement was detected relative to the seated baseline.",
}


def prepare_meditation_report(report):
    """Add clear correction text; infer legacy events only when one check failed."""
    details = report.get("details") or {}
    failed_checks = [
        check.get("key") for check in details.get("checks", [])
        if check.get("key") in MEDITATION_ADVICE and float(check.get("adjustment_seconds") or 0) > 0
    ]
    legacy_reason = MEDITATION_ADVICE[failed_checks[0]] if len(failed_checks) == 1 else None
    for item in details.get("timeline", []):
        keys = item.get("reason_keys") or []
        item["reasons"] = [MEDITATION_ADVICE[key] for key in keys if key in MEDITATION_ADVICE]
        if not item["reasons"] and item.get("status") == "adjustment" and legacy_reason:
            item["reasons"] = [legacy_reason]
    return report


def current_meditation_plan():
    plan = dict(session.get("meditation_plan", MEDITATION_DEFAULT))
    selected_music = MUSIC_ALIASES.get(plan.get("music"), plan.get("music"))
    plan["music"] = selected_music if selected_music in MUSIC_OPTIONS else MEDITATION_DEFAULT["music"]
    return plan


def meditation_music_url(selected_music):
    filename = MUSIC_TRACKS.get(selected_music)
    return url_for("static", filename=f"meditation_music/{filename}") if filename else None


def login_required():
    if not session.get("username"):
        return redirect(url_for("web.login"))
    # Refresh the ID from SQLite on every request. A browser cookie can outlive
    # a recreated/restored database and otherwise point at a different user row.
    user = get_or_create_user(session["username"])
    session["user_id"] = user["id"]
    return None


@web_bp.route("/", methods=["GET", "POST"])
def login():
    if session.get("username"):
        return redirect(url_for("web.dashboard"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        if not username:
            flash("Please enter your name.")
        else:
            session.clear()
            user = get_or_create_user(username)
            session["username"] = username
            session["user_id"] = user["id"]
            return redirect(url_for("web.dashboard"))
    return render_template("login.html")


@web_bp.get("/dashboard")
def dashboard():
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    workout_plan = dict(session.get("workout_plan", WORKOUT_DEFAULT))
    if workout_plan.get("reps") not in REP_OPTIONS:
        workout_plan["reps"] = WORKOUT_DEFAULT["reps"]
        session["workout_plan"] = workout_plan
    return render_template(
        "dashboard.html",
        selected_mode=session.get("session_mode"),
        workout_plan=workout_plan,
        workout_presets=session.get("workout_presets", {}),
        meditation_plan=current_meditation_plan(),
        breathwork_plan=session.get("breathwork_plan", MEDITATION_DEFAULT.copy()),
        exercises=EXERCISES,
        set_options=SET_OPTIONS,
        rep_options=REP_OPTIONS,
        duration_options=DURATION_OPTIONS,
        music_options=MUSIC_OPTIONS,
        workout_history=get_users_exercises(session["user_id"]),
        meditation_history=get_users_meditation_sessions(session["user_id"]),
        yoga_history=get_users_yoga_sessions(session["user_id"]),
        yoga_reports=get_users_yoga_reports(session["user_id"]),
    )


@web_bp.post("/choose-mode")
def choose_mode():
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    mode = request.form.get("mode", "")
    if mode == "workout":
        session["session_mode"] = mode
        session["workout_plan"] = WORKOUT_DEFAULT.copy()
    elif mode == "meditation":
        session["session_mode"] = mode
        session["meditation_plan"] = MEDITATION_DEFAULT.copy()
    elif mode == "yoga":
        session["session_mode"] = mode
    else:
        flash("Choose Workout or Yoga & Meditation to continue.")
    return redirect(url_for("web.dashboard"))


@web_bp.post("/save-workout-plan")
def save_workout_plan():
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    exercise = request.form.get("exercise", "")
    sets = request.form.get("sets", type=int)
    reps = request.form.get("reps", type=int)
    if exercise not in EXERCISES or sets not in SET_OPTIONS or reps not in REP_OPTIONS:
        flash("Choose a valid exercise, set count, and reps per set.")
    elif request.form.get("save_preset") == "1":
        presets = dict(session.get("workout_presets", {}))
        presets[exercise] = {"sets": sets, "reps": reps}
        session["workout_presets"] = presets
        flash(f"{exercise} plan saved as a preset.")
    else:
        session["workout_plan"] = {"exercise": exercise, "sets": sets, "reps": reps}
        session["session_mode"] = "workout"
        flash("Workout plan saved.")
    return redirect(url_for("web.dashboard"))


@web_bp.post("/workout/start")
def start_workout():
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    exercise = request.form.get("exercise", "")
    sets = request.form.get("sets", type=int)
    reps = request.form.get("reps", type=int)
    if exercise not in EXERCISES or sets not in SET_OPTIONS or reps not in REP_OPTIONS:
        flash("Choose a valid exercise, set count, and reps per set.")
        return redirect(url_for("web.dashboard"))
    session["workout_plan"] = {"exercise": exercise, "sets": sets, "reps": reps}
    session["session_mode"] = "workout"
    return redirect(url_for("web.workout_session"))


@web_bp.get("/workout/session")
def workout_session():
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    if session.get("session_mode") != "workout":
        flash("Choose Workout and save a workout plan first.")
        return redirect(url_for("web.dashboard"))
    plan = session.get("workout_plan", WORKOUT_DEFAULT)
    return render_template(
        "workout_session.html",
        plan=plan,
        groq_voice_enabled=bool(os.environ.get("GROQ_API_KEY")),
    )


@web_bp.post("/save-meditation-plan")
def save_meditation_plan():
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    duration = request.form.get("duration", type=int)
    music = request.form.get("music", "")
    music = MUSIC_ALIASES.get(music, music)
    if duration not in DURATION_OPTIONS or music not in MUSIC_OPTIONS:
        flash("Choose one of the available duration and music options.")
    else:
        session["meditation_plan"] = {"duration": duration, "music": music}
        session["session_mode"] = "meditation"
        flash("Meditation plan saved.")
    return redirect(url_for("web.dashboard"))


@web_bp.get("/meditation/session")
def meditation_session():
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    if session.get("session_mode") != "meditation":
        flash("Choose Yoga & Meditation and save a plan first.")
        return redirect(url_for("web.dashboard"))
    plan = current_meditation_plan()
    return render_template(
        "meditation_session.html",
        plan=plan,
        music_url=meditation_music_url(plan.get("music")),
        groq_voice_enabled=bool(os.environ.get("GROQ_API_KEY")),
    )



BREATHWORK_VOICE_CUES = {
    "inhale": "Breathe in",
    "exhale": "Breathe out",
    "prepare": "Sit comfortably and keep your body visible. Breathing guidance will begin when your seated posture is ready.",
    "pause": "Session paused. Breathe naturally.",
    "resume": "Checking your seated posture before resuming.",
    "stop": "Session stopped. Return to your natural breathing.",
    "complete": "Your Breathwork session is complete. Return to your natural breathing.",
}


@lru_cache(maxsize=7)
def breathwork_voice_audio(cue):
    audio = TextToSpeech().speak(BREATHWORK_VOICE_CUES[cue])
    if not audio:
        raise ValueError("No speech audio returned")
    return audio


@web_bp.get("/breathwork/voice/<cue>")
def breathwork_voice(cue):
    auth_redirect = login_required()
    if auth_redirect:
        return jsonify(error="Sign in to use voice guidance."), 401
    if cue not in BREATHWORK_VOICE_CUES:
        return jsonify(error="Unknown voice cue."), 404
    try:
        return Response(breathwork_voice_audio(cue), mimetype="audio/mpeg")
    except Exception:
        return jsonify(error="Voice is temporarily unavailable."), 503


@web_bp.post("/breathwork/plan")
def save_breathwork_plan():
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    duration = request.form.get("duration", type=int)
    music = request.form.get("music", "")
    if duration not in DURATION_OPTIONS or music not in MUSIC_OPTIONS:
        return jsonify(saved=False, error="Choose a valid duration and music option."), 400
    session["breathwork_plan"] = {"duration": duration, "music": music}
    session["session_mode"] = "meditation"
    return jsonify(saved=True, duration=duration, music=music)


@web_bp.get("/breathwork/session")
def breathwork_session():
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    session["session_mode"] = "meditation"
    plan = session.get("breathwork_plan", MEDITATION_DEFAULT.copy())
    return render_template("breathwork_session.html", plan=plan,
                           music_url=meditation_music_url(plan.get("music")))


@web_bp.get("/yoga/surya-namaskar")
def surya_namaskar_session():
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    if session.get("session_mode") != "yoga":
        flash("Choose Yoga and open Surya Namaskar first.")
        return redirect(url_for("web.dashboard"))
    return render_template(
        "surya_namaskar_session.html",
        groq_voice_enabled=bool(os.environ.get("GROQ_API_KEY")),
    )


@web_bp.get("/yoga/reports")
def yoga_reports():
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    return render_template("yoga_reports.html", reports=get_users_yoga_reports(session["user_id"]))


@web_bp.get("/yoga/reports/<int:report_id>")
def yoga_report_view(report_id):
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    report = get_yoga_report(report_id, session["user_id"])
    if report is None:
        return "Report not found.", 404
    return render_template("yoga_report.html", report=report)


@web_bp.get("/yoga/reports/<int:report_id>/download")
def download_yoga_report(report_id):
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    report = get_yoga_report(report_id, session["user_id"])
    if report is None:
        return "Report not found.", 404

    return Response(
        build_yoga_report_pdf(report),
        mimetype="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=fitflow-yoga-report-{report_id}.pdf"},
    )


@web_bp.get("/meditation/reports/<int:report_id>")
def meditation_report_view(report_id):
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    report = get_meditation_report(report_id, session["user_id"])
    if report is None:
        return "Report not found.", 404
    return render_template("meditation_report.html", report=prepare_meditation_report(report))


@web_bp.get("/meditation/reports/<int:report_id>/download")
def download_meditation_report(report_id):
    auth_redirect = login_required()
    if auth_redirect:
        return auth_redirect
    report = get_meditation_report(report_id, session["user_id"])
    if report is None:
        return "Report not found.", 404
    return Response(
        build_meditation_report_pdf(prepare_meditation_report(report)),
        mimetype="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=fitflow-meditation-report-{report_id}.pdf"},
    )


@web_bp.post("/meditation/complete")
def complete_meditation():
    auth_redirect = login_required()
    if auth_redirect:
        return jsonify(saved=False, error="Your session expired. Please sign in again."), 401
    if session.get("session_mode") != "meditation":
        return jsonify(saved=False, error="No active meditation session was found."), 400

    plan = current_meditation_plan()
    body = request.get_json(silent=True) or {}
    raw_report = body.get("report") if isinstance(body.get("report"), dict) else {}

    def bounded_number(value, maximum):
        try:
            return round(max(0.0, min(float(value), maximum)), 2)
        except (TypeError, ValueError):
            return 0.0

    duration_cap = int(plan.get("duration", MEDITATION_DEFAULT["duration"])) * 60
    report = {
        "active_seconds": bounded_number(raw_report.get("active_seconds"), duration_cap),
        "assessable_seconds": bounded_number(raw_report.get("assessable_seconds"), duration_cap),
        "good_seconds": bounded_number(raw_report.get("good_seconds"), duration_cap),
        "adjustment_seconds": bounded_number(raw_report.get("adjustment_seconds"), duration_cap),
        "not_assessable_seconds": bounded_number(raw_report.get("not_assessable_seconds"), duration_cap),
        "tracking_coverage_percent": bounded_number(raw_report.get("tracking_coverage_percent"), 100),
        "posture_consistency_percent": raw_report.get("posture_consistency_percent"),
        "checks": [],
        "timeline": [],
        "note": "Camera-based estimates of visible seated posture only; not a measure of mindfulness or meditation quality.",
    }
    if "movement_events" in raw_report:
        report["movement_events"] = int(bounded_number(raw_report.get("movement_events"), duration_cap * 2))
    try:
        overall = report["posture_consistency_percent"]
        report["posture_consistency_percent"] = (
            None if overall is None else bounded_number(overall, 100)
        )
        for item in raw_report.get("checks", [])[:5]:
            if not isinstance(item, dict):
                continue
            report["checks"].append({
                "key": str(item.get("key", "check"))[:32],
                "label": str(item.get("label", "Posture check"))[:48],
                "good_seconds": bounded_number(item.get("good_seconds"), duration_cap),
                "adjustment_seconds": bounded_number(item.get("adjustment_seconds"), duration_cap),
                "consistency_percent": None if item.get("consistency_percent") is None else bounded_number(item.get("consistency_percent"), 100),
            })
        for item in raw_report.get("timeline", [])[:80]:
            if not isinstance(item, dict) or item.get("status") not in {"adjustment", "not_assessable"}:
                continue
            raw_reasons = item.get("reason_keys", [])
            reason_keys = [key for key in raw_reasons if key in MEDITATION_ADVICE] if isinstance(raw_reasons, list) else []
            report["timeline"].append({
                "status": item["status"],
                "start_seconds": bounded_number(item.get("start_seconds"), duration_cap),
                "end_seconds": bounded_number(item.get("end_seconds"), duration_cap),
                "reason_keys": reason_keys,
            })
    except (TypeError, ValueError):
        report["checks"], report["timeline"] = [], []

    report_id = add_meditation_session(
        session["user_id"],
        plan.get("duration", MEDITATION_DEFAULT["duration"]),
        plan.get("music", MEDITATION_DEFAULT["music"]),
        completed=True,
        report=report,
    )
    return jsonify(saved=True, report_id=report_id, report_url=url_for("web.meditation_report_view", report_id=report_id))

@web_bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("web.login"))

