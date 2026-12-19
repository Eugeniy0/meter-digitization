"""Development/example launcher. Production uses install.sh + WSGI server."""

from waitress import serve
from app import app

if __name__ == "__main__":
    serve(app, host="0.0.0.0", port=8080, threads=2)
