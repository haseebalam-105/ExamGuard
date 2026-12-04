import secrets
from functools import wraps

from flask import jsonify, redirect, request, session, url_for

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_access_code(db):
    while True:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
        if not db.execute("SELECT 1 FROM examinations WHERE access_code=?", (code,)).fetchone():
            return code


def teacher_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if session.get("teacher_id") is None:
            if request.path.startswith("/api/") or request.path.startswith("/evidence/"):
                return jsonify(error="Please sign in again."), 401
            return redirect(url_for("auth.login", next=request.path))
        return fn(*a, **kw)
    return wrapper


def api_error(msg, code=400):
    return jsonify(error=msg), code


def rows(cur):
    return [dict(r) for r in cur]
