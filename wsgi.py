import os

from app import create_app

application = create_app()
application.config["SECRET_KEY"] = os.environ["SECRET_KEY"]
