import atexit
import os
import tempfile
import unittest


DATABASE_FILE = tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False).name
os.environ["DATABASE_PATH"] = DATABASE_FILE
os.environ.pop("OPENAI_API_KEY", None)
atexit.register(lambda: os.path.exists(DATABASE_FILE) and os.remove(DATABASE_FILE))

from app import app, get_db  # noqa: E402


class QuestionPaperAppTests(unittest.TestCase):
    def setUp(self):
        app.config.update(TESTING=True)
        with app.app_context():
            db = get_db()
            db.execute("DELETE FROM password_resets")
            db.execute("DELETE FROM download_history")
            db.execute("DELETE FROM bank_questions")
            db.execute("DELETE FROM papers")
            db.execute("DELETE FROM users")
            db.commit()
        self.client = app.test_client()
        self.client.get("/api/auth/csrf")
        self.csrf = self.client.get("/api/auth/csrf").json["token"]

    def register(self, role="teacher", email="test@example.com"):
        response = self.client.post(
            "/api/auth/register",
            json={
                "name": "Test User",
                "email": email,
                "password": "secure-pass-123",
                "role": role,
            },
        )
        self.assertEqual(response.status_code, 201, response.json)
        self.csrf = response.json["csrf"]

    def generate(self, question_count=5, total_marks=17):
        return self.client.post(
            "/api/papers/generate",
            headers={"X-CSRF-Token": self.csrf},
            json={
                "institution": "Example University",
                "exam_name": "Midterm",
                "course": "Computer Science",
                "semester": "Semester 2",
                "subject": "Data Structures",
                "subject_code": "CS202",
                "syllabus": "Arrays\nStacks\nTrees",
                "number_of_questions": question_count,
                "total_marks": total_marks,
                "duration": 90,
                "difficulty": "Medium",
                "question_types": ["MCQ", "Short Answer"],
                "sections": 2,
                "pattern": "Answer all questions",
            },
        )

    def test_generation_distributes_marks_and_sections_exactly(self):
        self.register()
        response = self.generate()
        self.assertEqual(response.status_code, 201, response.json)
        paper = response.json["paper"]
        self.assertEqual(len(paper["questions"]), 5)
        self.assertEqual(sum(question["marks"] for question in paper["questions"]), 17)
        self.assertEqual({question["section"] for question in paper["questions"]}, {"Section A", "Section B"})
        self.assertTrue(all(question["answer"] for question in paper["questions"]))

    def test_students_cannot_read_or_export_answer_key(self):
        self.register(role="student", email="student@example.com")
        generated = self.generate()
        paper_id = generated.json["id"]
        self.assertNotIn("answer", generated.json["paper"]["questions"][0])
        loaded = self.client.get(f"/api/papers/{paper_id}")
        self.assertNotIn("answer", loaded.json["paper"]["questions"][0])
        export = self.client.get(f"/api/papers/{paper_id}/export/key/pdf")
        self.assertEqual(export.status_code, 403)

    def test_student_edits_preserve_hidden_answer_and_deleted_marks(self):
        self.register(role="student", email="edit@example.com")
        generated = self.generate()
        paper_id = generated.json["id"]
        questions = generated.json["paper"]["questions"]
        original_count = len(questions)
        del questions[1]
        questions[-1]["marks"] += 4
        response = self.client.put(
            f"/api/papers/{paper_id}",
            headers={"X-CSRF-Token": self.csrf},
            json={"questions": questions},
        )
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(len(response.json["paper"]["questions"]), original_count - 1)
        self.assertEqual(sum(question["marks"] for question in response.json["paper"]["questions"]), 17)
        self.assertNotIn("answer", response.json["paper"]["questions"][0])

    def test_invalid_marks_and_missing_question_types_are_rejected(self):
        self.register(email="validation@example.com")
        bad_marks = self.generate(question_count=5, total_marks=4)
        self.assertEqual(bad_marks.status_code, 400)
        payload = {
            "institution": "Example University",
            "exam_name": "Midterm",
            "course": "CS",
            "semester": "2",
            "subject": "Algorithms",
            "syllabus": "Graphs",
            "number_of_questions": 2,
            "total_marks": 10,
            "duration": 60,
            "difficulty": "Medium",
            "question_types": [],
            "sections": 1,
        }
        no_types = self.client.post(
            "/api/papers/generate",
            headers={"X-CSRF-Token": self.csrf},
            json=payload,
        )
        self.assertEqual(no_types.status_code, 400)

    def test_teacher_exports_separate_files_and_download_history(self):
        self.register(email="exports@example.com")
        generated = self.generate()
        paper_id = generated.json["id"]
        paper_export = self.client.get(f"/api/papers/{paper_id}/export/paper/pdf")
        key_export = self.client.get(f"/api/papers/{paper_id}/export/key/docx")
        self.assertEqual(paper_export.status_code, 200)
        self.assertEqual(paper_export.mimetype, "application/pdf")
        self.assertEqual(key_export.status_code, 200)
        self.assertIn("wordprocessingml", key_export.mimetype)
        history = self.client.get("/api/dashboard").json["downloads"]
        self.assertEqual(len(history), 2)
        self.assertEqual({item["kind"] for item in history}, {"paper", "key"})

    def test_question_bank_create_filter_update_delete(self):
        self.register(email="bank@example.com")
        headers = {"X-CSRF-Token": self.csrf}
        created = self.client.post(
            "/api/questions",
            headers=headers,
            json={
                "subject": "Algorithms",
                "unit": "Graphs",
                "question": "Explain breadth-first search.",
                "answer": "Explore vertices level by level.",
                "type": "Short Answer",
                "marks": 4,
                "difficulty": "Medium",
            },
        )
        self.assertEqual(created.status_code, 201)
        question_id = created.json["id"]
        filtered = self.client.get("/api/questions?subject=Algorithm&marks=4")
        self.assertEqual(len(filtered.json["questions"]), 1)
        updated = self.client.put(
            f"/api/questions/{question_id}",
            headers=headers,
            json={
                "subject": "Algorithms",
                "unit": "Graphs",
                "question": "Compare BFS and DFS.",
                "answer": "BFS explores by level; DFS explores depth first.",
                "type": "Long Answer",
                "marks": 6,
                "difficulty": "Hard",
            },
        )
        self.assertEqual(updated.status_code, 200)
        deleted = self.client.delete(f"/api/questions/{question_id}", headers=headers)
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get("/api/questions").json["questions"], [])


if __name__ == "__main__":
    unittest.main()
