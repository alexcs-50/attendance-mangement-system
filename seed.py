"""Populate the database with demo students, courses and attendance.

Usage:  python seed.py
"""
import random
from datetime import date, timedelta

from app import app, get_db

STUDENTS = [
    ("MCA26001", "Aarav Sharma", "MCA"), ("MCA26002", "Diya Verma", "MCA"),
    ("MCA26003", "Kabir Singh", "MCA"), ("MCA26004", "Ishita Gupta", "MCA"),
    ("MCA26005", "Rohan Mehta", "MCA"), ("MCA26006", "Ananya Rao", "MCA"),
    ("MCA26007", "Vivaan Joshi", "MCA"), ("MCA26008", "Meera Nair", "MCA"),
    ("MCA26009", "Arjun Kapoor", "MCA"), ("MCA26010", "Sneha Iyer", "MCA"),
    ("MCA26011", "Yash Malhotra", "MCA"), ("MCA26012", "Priya Das", "MCA"),
]
COURSES = [
    ("MCA101", "Programming in Python", 4), ("MCA102", "Database Management Systems", 4),
    ("MCA103", "Data Structures", 4), ("MCA104", "Web Technologies", 3),
]
# probability of attending, per student index - a few chronic absentees
ATTEND_P = [0.95, 0.9, 0.6, 0.92, 0.85, 0.97, 0.7, 0.88, 0.93, 0.8, 0.55, 0.9]


def run():
    random.seed(42)
    with app.app_context():
        db = get_db()
        if db.execute("SELECT COUNT(*) FROM students").fetchone()[0]:
            print("Database already has data; skipping seed.")
            return
        teacher = db.execute("SELECT id FROM users WHERE username='teacher'").fetchone()["id"]
        for roll, name, prog in STUDENTS:
            db.execute("INSERT INTO students (roll_no,name,email,phone,program,semester) VALUES (?,?,?,?,?,1)",
                       (roll, name, f"{roll.lower()}@example.edu", "", prog))
        for code, title, cr in COURSES:
            db.execute("INSERT INTO courses (code,title,credits,teacher_id) VALUES (?,?,?,?)",
                       (code, title, cr, teacher))
        sids = [r["id"] for r in db.execute("SELECT id FROM students ORDER BY roll_no")]
        cids = [r["id"] for r in db.execute("SELECT id FROM courses ORDER BY code")]
        for c in cids:
            for s in sids:
                db.execute("INSERT INTO enrollments VALUES (?,?)", (s, c))
        days, d = [], date.today()
        while len(days) < 15:
            if d.weekday() < 5:
                days.append(d)
            d -= timedelta(days=1)
        for c in cids:
            for day in days:
                for i, s in enumerate(sids):
                    r = random.random()
                    status = "P" if r < ATTEND_P[i] - 0.05 else ("L" if r < ATTEND_P[i] else "A")
                    db.execute("INSERT INTO attendance (student_id,course_id,class_date,status,marked_by) "
                               "VALUES (?,?,?,?,?)", (s, c, day.isoformat(), status, teacher))
        db.commit()
        print(f"Seeded {len(sids)} students, {len(cids)} courses, {len(days)} class days.")


if __name__ == "__main__":
    run()
