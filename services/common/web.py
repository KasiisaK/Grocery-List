from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS


def create_app(name, api_path):
    """A Flask app with CORS, a /health route (for probes), JSON 404/405 errors, and the
    service's own API description (openapi.yaml, next to its app.py) at <api_path>/openapi.yaml."""
    app = Flask(name)
    CORS(app, resources={
        r"/api/v2/*": {
            "origins": "*",  # Change to the real frontend domain in production
            "methods": ["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            "allow_headers": ["Content-Type", "Authorization"],
        }
    })

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"})

    @app.get(f"{api_path}/openapi.yaml")
    def openapi():
        # Public on purpose: the Swagger page (/api-docs) reads it before anyone has logged in
        return send_from_directory(app.root_path, "openapi.yaml", mimetype="application/yaml")

    @app.errorhandler(404)
    def not_found(_error):
        return jsonify({"error": "Not found"}), 404

    @app.errorhandler(405)
    def method_not_allowed(_error):
        return jsonify({"error": "Method not allowed"}), 405

    return app
