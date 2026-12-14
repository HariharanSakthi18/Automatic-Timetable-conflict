from contextlib import closing
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import app, init_db


class TimetableAuthTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        app.config.update(
            TESTING=True,
            DATABASE=str(Path(self.temp_dir.name) / "test.sqlite3"),
            SECRET_KEY="test-secret",
        )
        init_db()
        self.teacher = app.test_client()

    def tearDown(self):
        self.teacher = None
        self.temp_dir.cleanup()

    def csrf_token(self, client, path):
        response = client.get(path)
        match = re.search(
            r'name="csrf_token" value="([^"]+)"',
            response.get_data(as_text=True),
        )
        self.assertIsNotNone(match, f"No CSRF token on {path}")
        return match.group(1)

    def register(self, client, username, role, class_code=""):
        token = self.csrf_token(client, "/register")
        return client.post(
            "/register",
            data={
                "csrf_token": token,
                "username": username,
                "role": role,
                "class_code": class_code,
                "password": "secure-pass-123",
                "confirm_password": "secure-pass-123",
            },
            follow_redirects=True,
        )

    def add_class(self, client, subject, class_name, start="09:00", end="10:00"):
        token = self.csrf_token(client, "/")
        return client.post(
            "/add",
            data={
                "csrf_token": token,
                "day": "Monday",
                "start": start,
                "end": end,
                "subject": subject,
                "faculty": "Taylor",
                "room": "R101",
                "cls": class_name,
            },
            follow_redirects=True,
        )

    def invite_code(self, teacher_name, class_name):
        with closing(sqlite3.connect(app.config["DATABASE"])) as db:
            row = db.execute(
                """
                SELECT cg.invite_code
                FROM class_groups AS cg
                JOIN users AS u ON u.id = cg.teacher_id
                WHERE u.username = ? AND cg.class_name = ? COLLATE NOCASE
                """,
                (teacher_name, class_name),
            ).fetchone()
        self.assertIsNotNone(row)
        return row[0]

    def test_students_only_see_their_assigned_class_and_cannot_edit(self):
        self.register(self.teacher, "teacher-one", "teacher")
        self.add_class(self.teacher, "Algorithms", "MCA A")
        self.add_class(self.teacher, "Databases", "MCA B")

        student = app.test_client()
        code = self.invite_code("teacher-one", "MCA A")
        self.register(student, "student-one", "student", code.lower())
        page = student.get("/")
        html = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        self.assertIn("Algorithms", html)
        self.assertNotIn("Databases", html)
        self.assertNotIn("Delete", html)
        self.assertNotIn("Add a class", html)
        self.assertNotIn("header-mark", html)
        self.assertIn("timetable-logo.png", html)
        self.assertIn("timetable-favicon.ico", html)

        token = self.csrf_token(student, "/")
        denied = student.post(
            "/add",
            data={
                "csrf_token": token,
                "day": "Monday",
                "start": "10:00",
                "end": "11:00",
                "subject": "Unauthorized",
                "faculty": "Taylor",
                "room": "R101",
                "cls": "MCA A",
            },
        )
        self.assertEqual(denied.status_code, 403)

    def test_teachers_only_manage_their_own_entries(self):
        self.register(self.teacher, "teacher-one", "teacher")
        self.add_class(self.teacher, "Algorithms", "MCA A")
        teacher_one_code = self.invite_code("teacher-one", "MCA A")

        other_teacher = app.test_client()
        self.register(other_teacher, "teacher-two", "teacher")
        self.add_class(other_teacher, "Physics", "MCA A")
        own_page = self.teacher.get("/")
        own_html = own_page.get_data(as_text=True)
        self.assertIn("Algorithms", own_html)
        self.assertNotIn("Physics", own_html)
        self.assertIn(teacher_one_code, own_html)

        with closing(sqlite3.connect(app.config["DATABASE"])) as db:
            class_id = db.execute(
                "SELECT id FROM timetable WHERE subject = 'Physics'"
            ).fetchone()[0]
        token = self.csrf_token(self.teacher, "/")
        denied_delete = self.teacher.post(
            f"/delete/{class_id}",
            data={"csrf_token": token},
        )
        self.assertEqual(denied_delete.status_code, 404)

        student = app.test_client()
        self.register(student, "student-one", "student", teacher_one_code)
        student_html = student.get("/").get_data(as_text=True)
        self.assertIn("Algorithms", student_html)
        self.assertNotIn("Physics", student_html)
        self.assertIn("teacher-one", student_html)
        self.assertNotIn("teacher-two", student_html)
        self.assertNotIn(teacher_one_code, student_html)

    def test_csrf_and_student_class_validation(self):
        response = self.teacher.post("/register", data={"username": "no-token"})
        self.assertEqual(response.status_code, 400)

        token = self.csrf_token(self.teacher, "/register")
        response = self.teacher.post(
            "/register",
            data={
                "csrf_token": token,
                "username": "student-one",
                "role": "student",
                "class_code": "not-a-valid-code",
                "password": "secure-pass-123",
                "confirm_password": "secure-pass-123",
            },
            follow_redirects=True,
        )
        self.assertIn("class access code is invalid", response.get_data(as_text=True))

    def test_names_with_initials_and_spaces_are_accepted(self):
        response = self.register(self.teacher, "  Hariharan   S.  ", "teacher")
        self.assertIn("Your account is ready", response.get_data(as_text=True))
        with closing(sqlite3.connect(app.config["DATABASE"])) as db:
            username = db.execute(
                "SELECT username FROM users WHERE role = 'teacher'"
            ).fetchone()[0]
        self.assertEqual(username, "Hariharan S.")

    def test_login_password_check_and_logout(self):
        self.register(self.teacher, "teacher-one", "teacher")
        with closing(sqlite3.connect(app.config["DATABASE"])) as db:
            password_hash = db.execute(
                "SELECT password_hash FROM users WHERE username = 'teacher-one'"
            ).fetchone()[0]
        self.assertNotEqual(password_hash, "secure-pass-123")

        logout_token = self.csrf_token(self.teacher, "/")
        self.teacher.post("/logout", data={"csrf_token": logout_token})

        login_token = self.csrf_token(self.teacher, "/login")
        invalid = self.teacher.post(
            "/login",
            data={
                "csrf_token": login_token,
                "username": "teacher-one",
                "password": "wrong-password",
            },
        )
        self.assertIn("Invalid name/username or password", invalid.get_data(as_text=True))

        valid = self.teacher.post(
            "/login",
            data={
                "csrf_token": login_token,
                "username": "teacher-one",
                "password": "secure-pass-123",
            },
        )
        self.assertEqual(valid.status_code, 302)
        self.assertEqual(self.teacher.get("/").status_code, 200)

    def test_timetable_filter_and_csv_export(self):
        self.register(self.teacher, "teacher-one", "teacher")
        self.add_class(self.teacher, "Algorithms", "MCA A")
        self.add_class(self.teacher, "Databases", "MCA B", "10:00", "11:00")

        filtered = self.teacher.get("/?q=algo&day=Monday")
        html = filtered.get_data(as_text=True)
        self.assertIn("Algorithms", html)
        self.assertNotIn("Databases", html)

        export = self.teacher.get("/export.csv?q=algo&day=Monday")
        self.assertEqual(export.status_code, 200)
        self.assertIn("text/csv", export.content_type)
        self.assertIn("Algorithms", export.get_data(as_text=True))
        self.assertNotIn("Databases", export.get_data(as_text=True))

    def test_branding_assets_are_served(self):
        client = app.test_client()
        logo = client.get("/static/timetable-logo.png")
        favicon = client.get("/static/timetable-favicon.ico")
        root_favicon = client.get("/favicon.ico")
        try:
            self.assertEqual(logo.status_code, 200)
            self.assertEqual(favicon.status_code, 200)
            self.assertEqual(root_favicon.status_code, 200)
            self.assertEqual(logo.mimetype, "image/png")
            self.assertEqual(favicon.mimetype, "image/x-icon")
            self.assertEqual(root_favicon.mimetype, "image/x-icon")
        finally:
            logo.close()
            favicon.close()
            root_favicon.close()

        page = client.get("/register").get_data(as_text=True)
        self.assertIn('rel="icon" type="image/png"', page)
        self.assertIn("timetable-logo.png?v=2", page)


if __name__ == "__main__":
    unittest.main()
