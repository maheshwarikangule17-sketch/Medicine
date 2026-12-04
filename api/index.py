import os
import sys
from urllib.parse import parse_qsl, unquote, urlencode

# Ensure project root is on sys.path for Vercel Python serverless runtime
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app import app as _flask_app  # noqa: E402


class VercelRewritePathMiddleware:
    """Restore original PATH_INFO when Vercel rewrites '/(.*)' to '/api/index'."""

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        raw_qs = environ.get("QUERY_STRING", "")
        restored_path = None

        if "__vpath=" in raw_qs:
            filtered_params = []
            for key, value in parse_qsl(raw_qs, keep_blank_values=True):
                if key == "__vpath" and restored_path is None:
                    restored_path = unquote(value)
                else:
                    filtered_params.append((key, value))
            environ["QUERY_STRING"] = urlencode(filtered_params)

        current_path = environ.get("PATH_INFO", "")
        if current_path in ("", "/api/index", "/api/index/"):
            target = restored_path
            if not target:
                matched = environ.get("HTTP_X_MATCHED_PATH", "")
                if matched and not matched.startswith("/api/index"):
                    target = matched
            if not target:
                target = "/"
            if not target.startswith("/"):
                target = "/" + target
            environ["PATH_INFO"] = target

        return self.wsgi_app(environ, start_response)


_flask_app.wsgi_app = VercelRewritePathMiddleware(_flask_app.wsgi_app)
app = _flask_app
