from flask import Blueprint, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from ..database import get_db

bp = Blueprint("auth", __name__)


@bp.route("/teacher/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        u = request.form.get("username", "").strip()
        p = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=? AND role='teacher'", (u,)).fetchone()
        if row and check_password_hash(row["password_hash"], p):
            session.clear()
            session["teacher_id"], session["teacher_name"] = row["id"], row["full_name"]
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/teacher") else url_for("teacher.dashboard"))
        error = "The username or password is incorrect."
    return render_template("login.html", error=error)


@bp.route("/teacher/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
