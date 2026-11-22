"""RepoRead AI - Flask application entry point.

Run with:
    python app.py

The application serves a small HTML/CSS/JavaScript frontend and a JSON REST API.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

import database
from config import Config
from routes.api_routes import api_bp


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    Config.ensure_runtime_dirs()
    database.init_db(app)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    app.register_blueprint(api_bp)

    @app.context_processor
    def inject_globals():
        return {"current_year": datetime.now(timezone.utc).year}

    @app.get("/")
    def index():
        return render_template("index.html", active_page="home")

    @app.get("/dashboard")
    def dashboard():
        return render_template("dashboard.html", active_page="dashboard")

    @app.get("/history")
    def history_page():
        return render_template("history.html", active_page="history")

    @app.get("/pr-studio")
    def pr_studio_page():
        return render_template("pr_studio.html", active_page="pr_studio")

    @app.get("/settings")
    def settings_page():
        return render_template("settings.html", active_page="settings")

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'",
        )
        return response

    @app.errorhandler(404)
    def not_found(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": {"code": "not_found", "message": "That API endpoint does not exist."}}), 404
        return render_template("404.html", active_page=""), 404

    @app.errorhandler(405)
    def method_not_allowed(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": {"code": "method_not_allowed", "message": "That HTTP method is not allowed here."}}), 405
        return render_template("404.html", active_page=""), 405

    @app.errorhandler(413)
    def payload_too_large(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": {"code": "payload_too_large", "message": "The request body is too large."}}), 413
        return "Request body too large", 413

    @app.errorhandler(Exception)
    def unhandled_error(error):
        if isinstance(error, HTTPException):
            return error
        app.logger.exception("Unhandled server error")
        if request.path.startswith("/api/"):
            return jsonify(
                {
                    "error": {
                        "code": "internal_error",
                        "message": "An unexpected server error occurred. Please try again.",
                    }
                }
            ), 500
        return render_template("500.html", active_page=""), 500

    return app


app = create_app()

if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "0") == "1"
    print(f"\nRepoRead AI running at http://127.0.0.1:{port}\n")
    app.run(host="127.0.0.1", port=port, debug=debug, threaded=True)
