from flask_socketio import SocketIO

socketio = SocketIO(async_mode="threading", max_http_buffer_size=1_000_000)
