"""Development/example launcher. Production uses install.sh + WSGI server.

HTTP (Waitress) always listens on 8080. When SSL_CERT and SSL_KEY are set
(install.sh generates a self-signed certificate), an additional HTTPS listener
on HTTPS_PORT (default 8443) is started, so the mobile camera works over the
local network where browsers require a secure context.
"""

from __future__ import annotations

import os
import threading

from waitress import serve
from werkzeug.serving import make_server

from app import app


def _start_https(cert: str, key: str, port: int):
    server = make_server(
        "0.0.0.0", port, app, threaded=True, ssl_context=(cert, key)
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


if __name__ == "__main__":
    https_port = int(os.environ.get("HTTPS_PORT", "8443"))
    cert = os.environ.get("SSL_CERT", "")
    key = os.environ.get("SSL_KEY", "")
    if cert and key and os.path.exists(cert) and os.path.exists(key):
        try:
            _start_https(cert, key, https_port)
            print(f"[https] listening on 0.0.0.0:{https_port}", flush=True)
        except Exception as exc:  # keep HTTP working even if TLS fails
            print(f"[https] disabled: {exc}", flush=True)
    serve(app, host="0.0.0.0", port=8080, threads=2)
