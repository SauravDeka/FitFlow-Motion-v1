from flask import Flask
from pathlib import Path
from dotenv import load_dotenv

from services.extensions import socketio
from services.persistence.database import init_app as init_database
from services.web.routes import web_bp
from services.coach_chat import coach_chat_bp, init_app as init_coach_chat


def create_app():
    load_dotenv(Path(__file__).resolve().parent / ".env")
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "local-development-key-change-later"
    init_database(app)
    init_coach_chat(app)
    app.register_blueprint(web_bp)
    app.register_blueprint(coach_chat_bp)
    socketio.init_app(app)
    # Import the event handlers after creating the Socket.IO extension.
    from services.web import realtime  # noqa: F401
    return app


if __name__ == "__main__":
    app = create_app()
    socketio.run(app, debug=True, use_reloader=False, allow_unsafe_werkzeug=True)
