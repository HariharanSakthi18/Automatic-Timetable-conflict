import csv
import functools
import io
import os
import re
import secrets
import sqlite3
from pathlib import Path

from flask import (
    Flask,
    Response,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from scheduler import find_conflicts, free_slot, group_by_day, merge_sort

app = Flask(__name__, instance_relative_config=True)
os.makedirs(app.instance_path, exist_ok=True)
app.config.from_mapping(
    DATABASE=os.path.join(app.instance_path, "timetable.sqlite3"),
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
NAME_CHARACTERS = set(" ._'-")


def valid_login_name(value):
    return (
        2 <= len(value) <= 60
        and value[0].isalnum()
        and all(character.isalnum() or character in NAME_CHARACTERS for character in value)
    )


def init_db():
    database = os.fspath(app.config["DATABASE"])
    directory = os.path.dirname(database)
    if directory:
        os.makedirs(directory, exist_ok=True)
    db = sqlite3.connect(database)
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('teacher', 'student')),
                class_name TEXT,
                class_group_id INTEGER REFERENCES class_groups(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CHECK (
                    (role = 'teacher' AND class_name IS NULL) OR
                    (role = 'student' AND class_name IS NOT NULL)
                )
            );
            CREATE TABLE IF NOT EXISTS timetable (
                id INTEGER PRIMARY KEY,
                teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                day TEXT NOT NULL CHECK (
                    day IN ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday')
                ),
                start INTEGER NOT NULL CHECK (start >= 0 AND start < 1440),
                end INTEGER NOT NULL CHECK (end > start AND end <= 1440),
                subject TEXT NOT NULL,
                faculty TEXT NOT NULL,
                room TEXT NOT NULL,
                cls TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS class_groups (
                id INTEGER PRIMARY KEY,
                teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                class_name TEXT NOT NULL COLLATE NOCASE,
                invite_code TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (teacher_id, class_name)
            );
            CREATE INDEX IF NOT EXISTS timetable_teacher_day_start
                ON timetable (teacher_id, day, start);
            CREATE INDEX IF NOT EXISTS timetable_class_day_start
                ON timetable (cls COLLATE NOCASE, day, start);
            """
        )
        columns = {
            row[1] for row in db.execute("PRAGMA table_info(users)").fetchall()
        }
        if "class_group_id" not in columns:
            db.execute(
                "ALTER TABLE users ADD COLUMN class_group_id "
                "INTEGER REFERENCES class_groups(id) ON DELETE SET NULL"
            )
    finally:
        db.close()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


with app.app_context():
    init_db()


@app.before_request
def protect_post_requests():
    if request.method == "POST":
        expected = session.get("_csrf_token", "")
        supplied = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, supplied):
            abort(400, description="The form expired. Reload the page and try again.")


@app.before_request
def load_logged_in_user():
    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        row = get_db().execute(
            """
            SELECT id, username, role, class_name, class_group_id
            FROM users WHERE id = ?
            """,
            (user_id,),
        ).fetchone()
        if row is None:
            session.clear()
        else:
            g.user = dict(row)


@app.context_processor
def inject_template_context():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return {"csrf_token": session["_csrf_token"], "current_user": g.get("user")}


@app.template_filter("clock")
def clock(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def login_required(view):
    @functools.wraps(view)
    def wrapped_view(**kwargs):
        if g.user is None:
            return redirect(url_for("login"))
        return view(**kwargs)

    return wrapped_view


def teacher_required(view):
    @functools.wraps(view)
    @login_required
    def wrapped_view(**kwargs):
        if g.user["role"] != "teacher":
            abort(403)
        return view(**kwargs)

    return wrapped_view


def to_minutes(value):
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def get_schedule(user):
    if user["role"] == "teacher":
        rows = get_db().execute(
            """
            SELECT t.*, u.username AS teacher_name
            FROM timetable AS t
            JOIN users AS u ON u.id = t.teacher_id
            WHERE t.teacher_id = ?
            """,
            (user["id"],),
        ).fetchall()
    else:
        rows = get_db().execute(
            """
            SELECT t.*, u.username AS teacher_name
            FROM timetable AS t
            JOIN users AS u ON u.id = t.teacher_id
            JOIN class_groups AS cg
                ON cg.teacher_id = t.teacher_id
                AND cg.class_name = t.cls COLLATE NOCASE
            WHERE cg.id = ?
            """,
            (user["class_group_id"],),
        ).fetchall()
    return [dict(row) for row in rows]


def ensure_class_group(teacher_id, class_name):
    db = get_db()
    group = db.execute(
        "SELECT id FROM class_groups WHERE teacher_id = ? AND class_name = ? COLLATE NOCASE",
        (teacher_id, class_name),
    ).fetchone()
    if group is not None:
        return group["id"]

    while True:
        invite_code = secrets.token_hex(8)
        db.execute(
            """
            INSERT OR IGNORE INTO class_groups (teacher_id, class_name, invite_code)
            VALUES (?, ?, ?)
            """,
            (teacher_id, class_name, invite_code),
        )
        group = db.execute(
            "SELECT id FROM class_groups WHERE teacher_id = ? AND class_name = ? COLLATE NOCASE",
            (teacher_id, class_name),
        ).fetchone()
        if group is not None:
            return group["id"]


def filter_and_sort_schedule(rows, query="", day=""):
    query = query.casefold()
    if query:
        rows = [
            row
            for row in rows
            if any(
                query in str(row[field]).casefold()
                for field in ("subject", "faculty", "room", "cls", "teacher_name")
            )
        ]
    if day in DAYS:
        rows = [row for row in rows if row["day"] == day]

    grouped = group_by_day(rows)
    return [
        row
        for schedule_day in DAYS
        for row in merge_sort(grouped.get(schedule_day, []))
    ]


def template_schedule():
    query = request.args.get("q", "").strip()[:80]
    day = request.args.get("day", "")
    if day not in DAYS:
        day = ""
    rows = filter_and_sort_schedule(get_schedule(g.user), query, day)
    conflicts = find_conflicts(rows)
    bad = {item["id"] for a, b, _ in conflicts for item in (a, b)}
    results = [(a, b, why, free_slot(rows, b)) for a, b, why in conflicts]
    class_groups = []
    if g.user["role"] == "teacher":
        class_groups = [
            dict(row)
            for row in get_db().execute(
                """
                SELECT class_name, invite_code
                FROM class_groups
                WHERE teacher_id = ?
                ORDER BY class_name COLLATE NOCASE
                """,
                (g.user["id"],),
            ).fetchall()
        ]
    return {
        "days": DAYS,
        "rows": rows,
        "bad": bad,
        "results": results,
        "query": query,
        "selected_day": day,
        "class_groups": class_groups,
    }


@app.get("/")
@login_required
def home():
    return render_template("index.html", **template_schedule())


@app.get("/favicon.ico")
def favicon():
    return send_from_directory(
        app.static_folder,
        "timetable-favicon.ico",
        mimetype="image/x-icon",
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user is not None:
        return redirect(url_for("home"))
    if request.method == "POST":
        username = " ".join(request.form.get("username", "").split())
        password = request.form.get("password", "")
        confirmation = request.form.get("confirm_password", "")
        role = request.form.get("role", "")
        class_code = request.form.get("class_code", "").strip().lower()
        class_group = None

        if not valid_login_name(username):
            flash(
                "Enter a name with 2–60 letters or numbers; spaces, initials, periods, hyphens, apostrophes, and underscores are allowed.",
                "error",
            )
        elif len(password) < 8:
            flash("Choose a password with at least 8 characters.", "error")
        elif password != confirmation:
            flash("The passwords do not match.", "error")
        elif role not in ("teacher", "student"):
            flash("Choose whether you are signing up as a teacher or student.", "error")
        else:
            if role == "student":
                class_group = get_db().execute(
                    """
                    SELECT id, class_name
                    FROM class_groups
                    WHERE invite_code = ?
                    """,
                    (class_code,),
                ).fetchone()
                if class_group is None:
                    flash(
                        "That class access code is invalid. Ask your teacher for the full 16-character code from their dashboard.",
                        "error",
                    )

            if role == "teacher" or class_group is not None:
                try:
                    cursor = get_db().execute(
                        """
                        INSERT INTO users
                            (username, password_hash, role, class_name, class_group_id)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            username,
                            generate_password_hash(password),
                            role,
                            class_group["class_name"] if class_group is not None else None,
                            class_group["id"] if class_group is not None else None,
                        ),
                    )
                    get_db().commit()
                except sqlite3.IntegrityError:
                    flash("That name or username is already in use. Choose a distinct one.", "error")
                else:
                    session.clear()
                    session["user_id"] = cursor.lastrowid
                    flash("Your account is ready.", "success")
                    return redirect(url_for("home"))
    return render_template("auth.html", mode="register")


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("home"))
    if request.method == "POST":
        username = " ".join(request.form.get("username", "").split())
        password = request.form.get("password", "")
        user = get_db().execute(
            "SELECT id, password_hash FROM users WHERE username = ? COLLATE NOCASE",
            (username,),
        ).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid name/username or password.", "error")
        else:
            session.clear()
            session["user_id"] = user["id"]
            return redirect(url_for("home"))
    return render_template("auth.html", mode="login")


@app.post("/logout")
@login_required
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("login"))


@app.post("/add")
@teacher_required
def add():
    keys = ("day", "start", "end", "subject", "faculty", "room", "cls")
    fields = {key: request.form.get(key, "").strip() for key in keys}
    if not all(fields.values()) or fields["day"] not in DAYS:
        flash("Fill in every field and choose a valid day.", "error")
    elif not TIME_PATTERN.fullmatch(fields["start"]) or not TIME_PATTERN.fullmatch(fields["end"]):
        flash("Enter valid 24-hour start and end times.", "error")
    elif to_minutes(fields["end"]) <= to_minutes(fields["start"]):
        flash("End time must be after start time.", "error")
    elif any(len(fields[key]) > 100 for key in ("subject", "faculty", "room", "cls")):
        flash("Subject, faculty, room, and class names must be 100 characters or fewer.", "error")
    else:
        class_name = " ".join(fields["cls"].split())
        ensure_class_group(g.user["id"], class_name)
        get_db().execute(
            """
            INSERT INTO timetable (teacher_id, day, start, end, subject, faculty, room, cls)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                g.user["id"],
                fields["day"],
                to_minutes(fields["start"]),
                to_minutes(fields["end"]),
                fields["subject"],
                fields["faculty"],
                fields["room"],
                class_name,
            ),
        )
        get_db().commit()
        flash("Class added to your timetable.", "success")
    return redirect(url_for("home"))


@app.post("/sample")
@teacher_required
def sample():
    db = get_db()
    db.execute("DELETE FROM timetable WHERE teacher_id = ?", (g.user["id"],))
    ensure_class_group(g.user["id"], "MCA A")
    ensure_class_group(g.user["id"], "MCA B")
    db.executemany(
        """
        INSERT INTO timetable (teacher_id, day, start, end, subject, faculty, room, cls)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (g.user["id"], "Monday", 540, 600, "DSA", "Priya", "R101", "MCA A"),
            (g.user["id"], "Monday", 570, 630, "DBMS", "Priya", "R102", "MCA B"),
            (g.user["id"], "Monday", 600, 660, "Python", "Kumar", "R101", "MCA A"),
            (g.user["id"], "Monday", 660, 720, "OS", "Devi", "R103", "MCA B"),
        ],
    )
    db.commit()
    flash("Your timetable was replaced with the sample schedule.", "success")
    return redirect(url_for("home"))


@app.post("/delete/<int:class_id>")
@teacher_required
def delete(class_id):
    cursor = get_db().execute(
        "DELETE FROM timetable WHERE id = ? AND teacher_id = ?",
        (class_id, g.user["id"]),
    )
    get_db().commit()
    if cursor.rowcount:
        flash("Class removed from your timetable.", "success")
    else:
        abort(404)
    return redirect(url_for("home"))


@app.get("/export.csv")
@login_required
def export_schedule():
    rows = filter_and_sort_schedule(
        get_schedule(g.user),
        request.args.get("q", "").strip()[:80],
        request.args.get("day", ""),
    )
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Day", "Start", "End", "Subject", "Faculty", "Room", "Class", "Teacher"])
    for row in rows:
        writer.writerow(
            [
                row["day"],
                f'{row["start"] // 60:02d}:{row["start"] % 60:02d}',
                f'{row["end"] // 60:02d}:{row["end"] % 60:02d}',
                row["subject"],
                row["faculty"],
                row["room"],
                row["cls"],
                row["teacher_name"],
            ]
        )
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": 'attachment; filename="timetable.csv"'},
    )


if __name__ == "__main__":
    app.run()
