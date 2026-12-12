"""Dimfact V2 Flask Application Factory (clean, modular, localhost-safe)."""

from __future__ import annotations

import os
from pathlib import Path

from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS

from backend.config import PROJECT_ROOT
from backend.routers import lineage, models, runs, sources, union_models
from backend.services.dbt_runner import find_dbt_executable

WEB_DIST_DIR = PROJECT_ROOT / "web" / "dist"


def create_app() -> Flask:
    app = Flask(__name__, static_folder=None)

    cors_origins = [
        o.strip()
        for o in os.environ.get(
            "DIMFACT_CORS_ORIGINS",
            "http://127.0.0.1:5050,http://localhost:5050,http://127.0.0.1:5173,http://localhost:5173",
        ).split(",")
        if o.strip()
    ]
    CORS(app, resources={r"/api/*": {"origins": cors_origins}})

    app.register_blueprint(sources.bp)
    app.register_blueprint(models.bp)
    app.register_blueprint(union_models.bp)
    app.register_blueprint(runs.bp)
    app.register_blueprint(lineage.bp)

    @app.get("/api/health")
    def health():
        return jsonify(
            {
                "status": "ok",
                "version": "1.6.0",
                "dbt_cli": find_dbt_executable() is not None,
                "vue_dist": (WEB_DIST_DIR / "index.html").exists(),
            }
        )

    @app.route("/", defaults={"path": ""})
    @app.route("/<path:path>")
    def serve_spa(path: str):
        if path == "api" or path.startswith("api/"):
            return jsonify({"error": f"Endpoint không tồn tại: /{path}"}), 404
        if not (WEB_DIST_DIR / "index.html").exists():
            return (
                "<h1>Dimfact V2 — Chưa build giao diện</h1>"
                "<p>Chạy <code>cd web && npm run build</code> rồi tải lại trang.</p>",
                503,
            )
        base = WEB_DIST_DIR.resolve()
        if path:
            candidate = (base / path).resolve()
            try:
                candidate.relative_to(base)
                if candidate.is_file():
                    return send_from_directory(str(base), path)
            except ValueError:
                return jsonify({"error": "Invalid path"}), 404
        return send_from_directory(str(base), "index.html")

    return app


def main() -> None:
    app = create_app()
    host = os.environ.get("DIMFACT_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(os.environ.get("DIMFACT_PORT", "5050"))
    debug = os.environ.get("DIMFACT_DEBUG", "").strip().lower() in ("1", "true", "yes")
    dbt_bin = find_dbt_executable()

    print("=" * 60)
    print("Dimfact v1.6.0 — Visual dbt Studio")
    print("=" * 60)
    print(f"Vue dist : {'OK' if (WEB_DIST_DIR / 'index.html').exists() else 'CHUA BUILD (cd web && npm run build)'}")
    print(f"dbt CLI  : {dbt_bin or 'Built-in DAG Executor'}")
    print(f"Server   : http://{host}:{port} (debug={'ON' if debug else 'OFF'})")
    print("=" * 60)
    app.run(host=host, port=port, debug=debug, threaded=True)


if __name__ == "__main__":
    main()
