"""HTTP endpoints and page for the independent FitFlow Coach chat feature."""

import logging
import os

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, session, url_for

from .agent import FitFlowChatAgent
from .database import (
    conversation_exists,
    create_conversation,
    delete_conversation,
    get_messages,
    get_recent_context,
    list_conversations,
    save_exchange,
)


logger = logging.getLogger(__name__)
coach_chat_bp = Blueprint("coach_chat", __name__)


@coach_chat_bp.before_request
def require_login():
    if not session.get("username"):
        if request.path.startswith("/coach/api/"):
            return jsonify(error="Sign in to use FitFlow Coach."), 401
        return redirect(url_for("web.login"))


@coach_chat_bp.get("/coach")
def coach_page():
    configured = bool(os.environ.get("GROQ_API_KEY", "").strip())
    embedded = request.args.get("embed") == "1"
    return render_template("coach_chat.html", groq_chat_ready=configured, embedded=embedded)


@coach_chat_bp.get("/coach/api/conversations")
def conversations_api():
    return jsonify(conversations=list_conversations(session["username"]))


@coach_chat_bp.post("/coach/api/conversations")
def create_conversation_api():
    conversation_id = create_conversation(session["username"])
    return jsonify(id=conversation_id, title="New conversation", messages=[]), 201


@coach_chat_bp.get("/coach/api/conversations/<int:conversation_id>")
def conversation_api(conversation_id):
    owner = session["username"]
    if not conversation_exists(owner, conversation_id):
        return jsonify(error="Conversation not found."), 404
    return jsonify(id=conversation_id, messages=get_messages(owner, conversation_id))


@coach_chat_bp.delete("/coach/api/conversations/<int:conversation_id>")
def delete_conversation_api(conversation_id):
    if not delete_conversation(session["username"], conversation_id):
        return jsonify(error="Conversation not found."), 404
    return jsonify(deleted=True)


@coach_chat_bp.post("/coach/api/conversations/<int:conversation_id>/messages")
def send_message_api(conversation_id):
    owner = session["username"]
    if not conversation_exists(owner, conversation_id):
        return jsonify(error="Conversation not found."), 404
    payload = request.get_json(silent=True)
    text = payload.get("message", "").strip() if isinstance(payload, dict) else ""
    if not text:
        return jsonify(error="Type a question first."), 400
    if len(text) > 2000:
        return jsonify(error="Keep each message under 2,000 characters."), 400

    history = get_recent_context(owner, conversation_id)
    try:
        answer = FitFlowChatAgent().reply(history, text)
    except Exception:
        logger.exception("FitFlow chat completion failed")
        if not os.environ.get("GROQ_API_KEY", "").strip():
            return jsonify(error="The Groq key is not available to the Flask app. Check GROQ_API_KEY in .env."), 503
        return jsonify(error="FitFlow Coach could not reply just now. Please try again."), 502

    if not save_exchange(owner, conversation_id, text, answer):
        return jsonify(error="This conversation is no longer available. Start a new chat."), 404
    return jsonify(message={"role": "assistant", "content": answer})
