"""Self-contained, persistent chat coach feature."""

from .routes import coach_chat_bp


def init_app(app):
    """Initialize the chat's private SQLite database under Flask instance/."""
    from .database import init_chat_database

    init_chat_database(app)
