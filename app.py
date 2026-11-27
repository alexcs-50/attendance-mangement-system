"""Student Management System - attendance management module.

Flask + SQLite application. Run with:  python app.py
"""
import csv
import io
import os
import secrets
import sqlite3
from datetime import date
from functools import wraps

from flask import (Flask, Response, abort, current_app, flash, g, redirect,
                   render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SHORTAGE_THRESHOLD = 75.0  # minimum attendance percentage
STATUS_LABEL = {"P": "Present", "A": "Absent", "L": "Late"}


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-change-me"),
        DATABASE=os.path.join(BASE_DIR, "sms.db"),
    )
    if config:
        app.config.update(config)

    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()

    register_routes(app)
    return app


# ---------------------------------------------------------------- database
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    with open(os.path.join(BASE_DIR, "schema.sql"), encoding="utf-8") as f:
        db.executescript(f.read())
    if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        db.execute("INSERT INTO users (username, full_name, password_hash, role) VALUES (?,?,?,?)",
                   ("admin", "System Administrator", generate_password_hash("admin123"), "admin"))
        db.execute("INSERT INTO users (username, full_name, password_hash, role) VALUES (?,?,?,?)",
                   ("teacher", "Demo Teacher", generate_password_hash("teacher123"), "teacher"))
        db.commit()


# ------------------------------------------------------------------- auth
def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if "user_id" not in session:
            return redirect(url_for("login", next=request.path))
        return view(*a, **kw)
    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*a, **kw):
        if session.get("role") != "admin":
            abort(403)
        return view(*a, **kw)
    return wrapped


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(16)
    return session["_csrf"]


# --------------------------------------------------------------- helpers
def attendance_summary(db, course_id=None, student_id=None):
    """Per (student, course) totals and percentage.

    percentage = (present + late) / total classes * 100
    """
    sql = """
        SELECT s.id AS student_id, s.roll_no, s.name,
               c.id AS course_id, c.code, c.title,
               COUNT(a.id) AS total,
               COALESCE(SUM(a.status = 'P'), 0) AS present,
               COALESCE(SUM(a.status = 'L'), 0) AS late,
               COALESCE(SUM(a.status = 'A'), 0) AS absent
        FROM enrollments e
        JOIN students s ON s.id = e.student_id
        JOIN courses c ON c.id = e.course_id
        LEFT JOIN attendance a ON a.student_id = s.id AND a.course_id = c.id
        WHERE 1=1
    """
    args = []
    if course_id:
        sql += " AND c.id = ?"
        args.append(course_id)
    if student_id:
        sql += " AND s.id = ?"
        args.append(student_id)
    sql += " GROUP BY s.id, c.id ORDER BY c.code, s.roll_no"
    rows = []
    for r in db.execute(sql, args).fetchall():
        d = dict(r)
        d["percent"] = round((d["present"] + d["late"]) * 100.0 / d["total"], 1) if d["total"] else None
        d["shortage"] = d["percent"] is not None and d["percent"] < SHORTAGE_THRESHOLD
        rows.append(d)
    return rows


def valid_date(value):
    try:
        date.fromisoformat(value)
        return True
    except (TypeError, ValueError):
        return False


def accessible_courses(db):
    if session.get("role") == "admin":
        return db.execute("SELECT * FROM courses ORDER BY code").fetchall()
    return db.execute("SELECT * FROM courses WHERE teacher_id = ? ORDER BY code",
                      (session["user_id"],)).fetchall()


def can_access_course(db, course_id):
    return any(c["id"] == course_id for c in accessible_courses(db))


# ---------------------------------------------------------------- routes
def register_routes(app):
    app.jinja_env.globals.update(csrf_token=csrf_token, STATUS_LABEL=STATUS_LABEL,
                                 THRESHOLD=SHORTAGE_THRESHOLD)

    @app.before_request
    def check_csrf():
        if request.method == "POST" and request.endpoint != "static":
            sent, expected = request.form.get("_csrf", ""), session.get("_csrf", "")
            if not expected or not secrets.compare_digest(sent, expected):
                abort(400, "Invalid CSRF token")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            user = get_db().execute("SELECT * FROM users WHERE username = ?",
                                    (request.form.get("username", "").strip(),)).fetchone()
            if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
                session.clear()
                session.update(user_id=user["id"], role=user["role"], name=user["full_name"])
                nxt = request.args.get("next", "")
                return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("dashboard"))
            flash("Invalid username or password.", "error")
        return render_template("login.html")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/")
    @login_required
    def dashboard():
        db = get_db()
        stats = {
            "students": db.execute("SELECT COUNT(*) FROM students").fetchone()[0],
            "courses": db.execute("SELECT COUNT(*) FROM courses").fetchone()[0],
            "records": db.execute("SELECT COUNT(*) FROM attendance").fetchone()[0],
        }
        today = db.execute(
            "SELECT COALESCE(SUM(status='P'),0) p, COALESCE(SUM(status='A'),0) a, "
            "COALESCE(SUM(status='L'),0) l FROM attendance WHERE class_date = ?",
            (date.today().isoformat(),)).fetchone()
        low = [r for r in attendance_summary(db) if r["shortage"]]
        courses = []
        for c in accessible_courses(db):
            rows = [r for r in attendance_summary(db, course_id=c["id"]) if r["percent"] is not None]
            held = sum(r["total"] for r in rows)
            avg = round(sum(r["present"] + r["late"] for r in rows) * 100.0 / held, 1) if held else None
            courses.append({**dict(c), "avg": avg, "enrolled": len(rows)})
        return render_template("dashboard.html", stats=stats, today=today, low=low[:8],
                               low_count=len(low), courses=courses)

    # ---------------- students
    @app.route("/students")
    @login_required
    def students():
        q = request.args.get("q", "").strip()
        like = f"%{q}%"
        rows = get_db().execute(
            "SELECT * FROM students WHERE roll_no LIKE ? OR name LIKE ? OR program LIKE ? ORDER BY roll_no",
            (like, like, like)).fetchall()
        return render_template("students.html", students=rows, q=q)

    def student_form(student=None):
        if request.method == "POST":
            f = request.form
            data = (f.get("roll_no", "").strip(), f.get("name", "").strip(), f.get("email", "").strip(),
                    f.get("phone", "").strip(), f.get("program", "").strip(), f.get("semester", "").strip())
            if not data[0] or not data[1] or not data[4] or not data[5].isdigit() or not 1 <= int(data[5]) <= 12:
                flash("Roll number, name, program and a semester (1-12) are required.", "error")
            else:
                db = get_db()
                try:
                    if student:
                        db.execute("UPDATE students SET roll_no=?, name=?, email=?, phone=?, program=?, semester=? "
                                   "WHERE id=?", (*data[:5], int(data[5]), student["id"]))
                    else:
                        db.execute("INSERT INTO students (roll_no,name,email,phone,program,semester) "
                                   "VALUES (?,?,?,?,?,?)", (*data[:5], int(data[5])))
                    db.commit()
                    flash("Student saved.", "ok")
                    return redirect(url_for("students"))
                except sqlite3.IntegrityError:
                    flash("A student with this roll number already exists.", "error")
        return render_template("student_form.html", student=student)

    @app.route("/students/new", methods=["GET", "POST"])
    @admin_required
    def student_new():
        return student_form()

    @app.route("/students/<int:sid>/edit", methods=["GET", "POST"])
    @admin_required
    def student_edit(sid):
        s = get_db().execute("SELECT * FROM students WHERE id=?", (sid,)).fetchone() or abort(404)
        return student_form(s)

    @app.post("/students/<int:sid>/delete")
    @admin_required
    def student_delete(sid):
        db = get_db()
        db.execute("DELETE FROM students WHERE id=?", (sid,))
        db.commit()
        flash("Student deleted.", "ok")
        return redirect(url_for("students"))

    @app.route("/students/<int:sid>")
    @login_required
    def student_detail(sid):
        db = get_db()
        s = db.execute("SELECT * FROM students WHERE id=?", (sid,)).fetchone() or abort(404)
        history = db.execute(
            "SELECT a.class_date, a.status, c.code, c.title FROM attendance a "
            "JOIN courses c ON c.id = a.course_id WHERE a.student_id=? "
            "ORDER BY a.class_date DESC LIMIT 30", (sid,)).fetchall()
        return render_template("student_detail.html", s=s, summary=attendance_summary(db, student_id=sid),
                               history=history)

    # ---------------- courses
    @app.route("/courses")
    @login_required
    def courses():
        rows = get_db().execute(
            "SELECT c.*, u.full_name AS teacher, "
            "(SELECT COUNT(*) FROM enrollments e WHERE e.course_id = c.id) AS enrolled "
            "FROM courses c LEFT JOIN users u ON u.id = c.teacher_id ORDER BY c.code").fetchall()
        return render_template("courses.html", courses=rows)

    def course_form(course=None):
        db = get_db()
        teachers = db.execute("SELECT id, full_name FROM users WHERE role='teacher' ORDER BY full_name").fetchall()
        if request.method == "POST":
            f = request.form
            code, title = f.get("code", "").strip().upper(), f.get("title", "").strip()
            credits = f.get("credits", "").strip()
            teacher_id = f.get("teacher_id") or None
            if not code or not title or not credits.isdigit() or int(credits) < 1:
                flash("Course code, title and positive credits are required.", "error")
            else:
                try:
                    if course:
                        db.execute("UPDATE courses SET code=?, title=?, credits=?, teacher_id=? WHERE id=?",
                                   (code, title, int(credits), teacher_id, course["id"]))
                    else:
                        db.execute("INSERT INTO courses (code,title,credits,teacher_id) VALUES (?,?,?,?)",
                                   (code, title, int(credits), teacher_id))
                    db.commit()
                    flash("Course saved.", "ok")
                    return redirect(url_for("courses"))
                except sqlite3.IntegrityError:
                    flash("This course code already exists.", "error")
        return render_template("course_form.html", course=course, teachers=teachers)

    @app.route("/courses/new", methods=["GET", "POST"])
    @admin_required
    def course_new():
        return course_form()

    @app.route("/courses/<int:cid>/edit", methods=["GET", "POST"])
    @admin_required
    def course_edit(cid):
        c = get_db().execute("SELECT * FROM courses WHERE id=?", (cid,)).fetchone() or abort(404)
        return course_form(c)

    @app.post("/courses/<int:cid>/delete")
    @admin_required
    def course_delete(cid):
        db = get_db()
        db.execute("DELETE FROM courses WHERE id=?", (cid,))
        db.commit()
        flash("Course deleted.", "ok")
        return redirect(url_for("courses"))

    @app.route("/courses/<int:cid>/enroll", methods=["GET", "POST"])
    @admin_required
    def course_enroll(cid):
        db = get_db()
        c = db.execute("SELECT * FROM courses WHERE id=?", (cid,)).fetchone() or abort(404)
        if request.method == "POST":
            chosen = {int(x) for x in request.form.getlist("student") if x.isdigit()}
            db.execute("DELETE FROM enrollments WHERE course_id=? AND student_id NOT IN (%s)"
                       % ",".join("?" * len(chosen)) if chosen else
                       "DELETE FROM enrollments WHERE course_id=?",
                       (cid, *chosen) if chosen else (cid,))
            for sid in chosen:
                db.execute("INSERT OR IGNORE INTO enrollments (student_id, course_id) VALUES (?,?)", (sid, cid))
            db.commit()
            flash("Enrollment updated.", "ok")
            return redirect(url_for("courses"))
        studs = db.execute(
            "SELECT s.*, EXISTS(SELECT 1 FROM enrollments e WHERE e.student_id=s.id AND e.course_id=?) AS enrolled "
            "FROM students s ORDER BY roll_no", (cid,)).fetchall()
        return render_template("enroll.html", course=c, students=studs)

    # ---------------- attendance
    @app.route("/attendance", methods=["GET", "POST"])
    @login_required
    def attendance_mark():
        db = get_db()
        courses_ = accessible_courses(db)
        cid = request.values.get("course", type=int) or (courses_[0]["id"] if courses_ else None)
        class_date = request.values.get("date") or date.today().isoformat()
        if not valid_date(class_date):
            class_date = date.today().isoformat()
        course = None
        roster = []
        if cid:
            if not can_access_course(db, cid):
                abort(403)
            course = db.execute("SELECT * FROM courses WHERE id=?", (cid,)).fetchone()
            roster = db.execute(
                "SELECT s.id, s.roll_no, s.name, a.status FROM enrollments e "
                "JOIN students s ON s.id = e.student_id "
                "LEFT JOIN attendance a ON a.student_id = s.id AND a.course_id = e.course_id AND a.class_date = ? "
                "WHERE e.course_id = ? ORDER BY s.roll_no", (class_date, cid)).fetchall()
        if request.method == "POST" and course:
            if class_date > date.today().isoformat():
                flash("Attendance cannot be marked for a future date.", "error")
            else:
                for r in roster:
                    status = request.form.get(f"status_{r['id']}")
                    if status in STATUS_LABEL:
                        db.execute(
                            "INSERT INTO attendance (student_id, course_id, class_date, status, marked_by) "
                            "VALUES (?,?,?,?,?) ON CONFLICT(student_id, course_id, class_date) "
                            "DO UPDATE SET status=excluded.status, marked_by=excluded.marked_by",
                            (r["id"], cid, class_date, status, session["user_id"]))
                db.commit()
                flash(f"Attendance saved for {course['code']} on {class_date}.", "ok")
                return redirect(url_for("attendance_mark", course=cid, date=class_date))
        return render_template("attendance_mark.html", courses=courses_, course=course, roster=roster,
                               class_date=class_date, today=date.today().isoformat())

    @app.route("/reports")
    @login_required
    def report():
        db = get_db()
        courses_ = accessible_courses(db)
        cid = request.args.get("course", type=int) or (courses_[0]["id"] if courses_ else None)
        rows, course, dates = [], None, 0
        if cid:
            if not can_access_course(db, cid):
                abort(403)
            course = db.execute("SELECT * FROM courses WHERE id=?", (cid,)).fetchone()
            rows = attendance_summary(db, course_id=cid)
            dates = db.execute("SELECT COUNT(DISTINCT class_date) FROM attendance WHERE course_id=?",
                               (cid,)).fetchone()[0]
        return render_template("report.html", courses=courses_, course=course, rows=rows, dates=dates)

    @app.route("/reports/export.csv")
    @login_required
    def report_csv():
        db = get_db()
        cid = request.args.get("course", type=int) or abort(400)
        if not can_access_course(db, cid):
            abort(403)
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["Roll No", "Name", "Course", "Total", "Present", "Late", "Absent", "Percent", "Shortage"])
        for r in attendance_summary(db, course_id=cid):
            # guard against spreadsheet formula injection
            name = r["name"] if not r["name"][:1] in "=+-@" else "'" + r["name"]
            w.writerow([r["roll_no"], name, r["code"], r["total"], r["present"], r["late"], r["absent"],
                        "" if r["percent"] is None else r["percent"], "Yes" if r["shortage"] else "No"])
        return Response(out.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=attendance_course_{cid}.csv"})


app = create_app()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
