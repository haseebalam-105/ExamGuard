import logging

from flask import Flask, jsonify, request, render_template

from . import config
from .database import close_db, init_db


def create_app():
    app = Flask(__name__, template_folder=str(config.FRONTEND_DIR / "templates"),
                static_folder=str(config.FRONTEND_DIR / "static"))
    app.secret_key = config.SECRET_KEY
    app.config.update(MAX_CONTENT_LENGTH=4 * 1024 * 1024, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    init_db()
    app.teardown_appcontext(close_db)

    from .routes import auth, student, teacher, testlab
    for m in (auth, student, teacher, testlab):
        app.register_blueprint(m.bp)

    @app.errorhandler(404)
    def nf(e):
        if request.path.startswith(("/api/", "/evidence/")):
            return jsonify(error="Not found."), 404
        return render_template("error.html", code=404, message="That page does not exist."), 404

    @app.errorhandler(413)
    def too_big(e):
        return jsonify(error="Upload too large."), 413

    @app.errorhandler(Exception)
    def boom(e):
        from werkzeug.exceptions import HTTPException
        if isinstance(e, HTTPException):
            return e
        logging.getLogger("examguard").exception("unhandled error")
        if request.path.startswith("/api/"):
            return jsonify(error="The server hit an unexpected problem. Try again."), 500
        return render_template("error.html", code=500, message="The server hit an unexpected problem."), 500

    return app
