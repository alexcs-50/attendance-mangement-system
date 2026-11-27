# Student Management System

A web-based **Student Management System** with a full **Attendance Management** module, built with Flask and SQLite.

Admins manage students and courses (each with a unique **course code**, e.g. `MCA101`), enroll students into courses, and review attendance reports. Teachers mark daily attendance (Present / Late / Absent) for the courses assigned to them. The system calculates attendance percentages and flags students below the **75 %** minimum.

## Features

- Secure login with hashed passwords, role-based access (admin / teacher) and CSRF protection
- Student CRUD with search (roll no, name, program)
- Course CRUD keyed by course code, teacher assignment and student enrollment
- Per-course, per-date attendance marking (re-marking updates, never duplicates)
- Dashboard: totals, today's attendance, per-course average, shortage alerts
- Attendance report per course with percentage bars and CSV export
- Student profile with per-course attendance and recent history
- Automated tests (pytest)

## Tech stack

Python 3.10+, Flask, SQLite (`sqlite3`), Jinja2 templates, plain CSS, pytest, gunicorn (deployment).

## Quick start

```bash
git clone https://github.com/<your-username>/student-management-system.git
cd student-management-system
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python seed.py        # optional: demo students, courses and attendance
python app.py         # http://127.0.0.1:5000
```

Demo accounts: `admin / admin123` and `teacher / teacher123`.
**Change these passwords and set `SECRET_KEY` before any real deployment.**

## Run the tests

```bash
python -m pytest -q
```

## Attendance formula

```
attendance % = (present + late) / total classes x 100
shortage     = attendance % < 75
```

## Project structure

```
app.py          Flask application, routes, database helpers
schema.sql      SQLite schema (6 tables)
seed.py         Demo data generator
templates/      Jinja2 pages
static/         Stylesheet
tests/          pytest suite
docs/           Screenshots and project report
```

## Database

`users`, `students`, `courses`, `enrollments`, `attendance` (unique per student + course + date), with foreign keys and cascading deletes.

## Deployment

```bash
SECRET_KEY=<long-random-string> gunicorn app:app
```

SQLite files are not durable on many free hosting tiers; use a persistent disk or move to PostgreSQL for production.

## License

MIT
