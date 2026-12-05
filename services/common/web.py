from flask import Flask, jsonify
from flask_cors import CORS


def create_app(name):
    """A Flask app with CORS, a /health route (for probes) and JSON 404/405 errors."""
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

    @app.errorhandler(404)
    def not_found(_error):
        return jsonify({"error": "Not found"}), 404

    @app.errorhandler(405)
    def method_not_allowed(_error):
        return jsonify({"error": "Method not allowed"}), 405

    return app
