import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

from flask import Flask, g, jsonify, make_response, render_template, request, send_file, session
from werkzeug.utils import secure_filename


ROOT = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get("DATABASE_PATH", ROOT / "question_papers.sqlite3"))
app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "").lower() == "true",
    MAX_CONTENT_LENGTH=10 * 1024 * 1024,
)

DIFFICULTIES = {"Easy", "Medium", "Hard"}
QUESTION_TYPES = {
    "MCQ",
    "Short Answer",
    "Long Answer",
    "Fill in the Blanks",
    "True or False",
    "Programming",
}


def get_db():
    if "db" not in g:
        DATABASE.parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            role TEXT NOT NULL CHECK(role IN ('teacher', 'student')),
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS papers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            payload TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS bank_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            subject TEXT NOT NULL,
            unit TEXT NOT NULL DEFAULT '',
            question TEXT NOT NULL,
            type TEXT NOT NULL,
            marks INTEGER NOT NULL CHECK(marks > 0),
            difficulty TEXT NOT NULL,
            answer TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS password_resets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            used INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS download_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK(kind IN ('paper', 'key')),
            format TEXT NOT NULL CHECK(format IN ('pdf', 'docx')),
            downloaded_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_papers_user_date ON papers(user_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_bank_user_subject ON bank_questions(user_id, subject);
        """
    )
    db.commit()


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 310000)
    return f"{salt.hex()}:{derived.hex()}"


def verify_password(password, stored):
    try:
        salt_hex, digest_hex = stored.split(":", 1)
        actual = hash_password(password, bytes.fromhex(salt_hex)).split(":", 1)[1]
        return hmac.compare_digest(actual, digest_hex)
    except (ValueError, TypeError):
        return False


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return get_db().execute(
        "SELECT id, name, email, role FROM users WHERE id = ?", (user_id,)
    ).fetchone()


def api_login_required(func):
    @wraps(func)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            return jsonify(error="Please sign in to continue."), 401
        return func(*args, **kwargs)

    return wrapped


@app.before_request
def protect_mutations():
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return
    if request.path.startswith("/api/auth/") and request.path in {
        "/api/auth/login",
        "/api/auth/register",
        "/api/auth/forgot",
        "/api/auth/reset",
    }:
        return
    supplied = request.headers.get("X-CSRF-Token", "")
    expected = session.get("csrf_token", "")
    if not expected or not hmac.compare_digest(supplied, expected):
        return jsonify(error="Your session token expired. Refresh the page and try again."), 400


@app.get("/")
def home():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return render_template("index.html")


@app.get("/api/auth/csrf")
def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify(token=session["csrf_token"])


@app.post("/api/auth/register")
def register():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    role = str(data.get("role", "student")).lower()
    if len(name) < 2 or len(name) > 80:
        return jsonify(error="Name must be between 2 and 80 characters."), 400
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify(error="Enter a valid email address."), 400
    if len(password) < 8:
        return jsonify(error="Password must be at least 8 characters."), 400
    if role not in {"teacher", "student"}:
        return jsonify(error="Choose a valid account role."), 400
    db = get_db()
    try:
        cursor = db.execute(
            "INSERT INTO users(name,email,role,password_hash,created_at) VALUES(?,?,?,?,?)",
            (name, email, role, hash_password(password), now_iso()),
        )
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify(error="An account with that email already exists."), 409
    session.clear()
    session["user_id"] = cursor.lastrowid
    session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify(user=dict(current_user()), csrf=session["csrf_token"]), 201


@app.post("/api/auth/login")
def login():
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if user is None or not verify_password(password, user["password_hash"]):
        return jsonify(error="Email or password is incorrect."), 401
    session.clear()
    session["user_id"] = user["id"]
    session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify(user=dict(current_user()), csrf=session["csrf_token"])


@app.post("/api/auth/logout")
@api_login_required
def logout():
    session.clear()
    return jsonify(ok=True)


@app.post("/api/auth/forgot")
def forgot_password():
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    user = get_db().execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
    response = {"message": "If that email is registered, reset instructions are ready."}
    if user:
        token = secrets.token_urlsafe(32)
        db = get_db()
        db.execute(
            "INSERT INTO password_resets(user_id,token_hash,expires_at) VALUES(?,?,?)",
            (
                user["id"],
                hashlib.sha256(token.encode()).hexdigest(),
                (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(),
            ),
        )
        db.commit()
        if os.environ.get("APP_ENV", "development") == "development":
            response["development_token"] = token
    return jsonify(response)


@app.post("/api/auth/reset")
def reset_password():
    data = request.get_json(silent=True) or {}
    token = str(data.get("token", ""))
    password = str(data.get("password", ""))
    if len(password) < 8:
        return jsonify(error="New password must be at least 8 characters."), 400
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    db = get_db()
    reset = db.execute(
        """SELECT id,user_id FROM password_resets
           WHERE token_hash=? AND used=0 AND expires_at>? ORDER BY id DESC LIMIT 1""",
        (token_hash, now_iso()),
    ).fetchone()
    if not reset:
        return jsonify(error="That reset link is invalid or has expired."), 400
    db.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(password), reset["user_id"]))
    db.execute("UPDATE password_resets SET used=1 WHERE user_id=?", (reset["user_id"],))
    db.commit()
    return jsonify(message="Password updated. You can now sign in.")


@app.get("/api/auth/me")
def me():
    user = current_user()
    if user is None:
        return jsonify(user=None, csrf=session.get("csrf_token"))
    return jsonify(user=dict(user), csrf=session["csrf_token"])


def clean_text(value, label, maximum=1000, required=True):
    value = str(value or "").strip()
    if required and not value:
        raise ValueError(f"{label} is required.")
    if len(value) > maximum:
        raise ValueError(f"{label} must be {maximum} characters or fewer.")
    return value


def normalize_question_types(types):
    if not isinstance(types, list):
        raise ValueError("Select at least one question type.")
    selected = list(dict.fromkeys(str(item) for item in types if str(item) in QUESTION_TYPES))
    if not selected:
        raise ValueError("Select at least one valid question type.")
    return selected


def fallback_question(topic, kind, marks, difficulty, index, subject):
    level = difficulty.lower()
    if kind == "MCQ":
        stem = f"Which statement best describes {topic} in {subject}?"
        choices = [
            f"A key principle or application of {topic}",
            f"An unrelated property of {subject}",
            f"A misconception about {topic}",
            f"A term with no connection to {topic}",
        ]
        answer = choices[0]
        return stem, choices, answer
    if kind == "Fill in the Blanks":
        return f"The central idea behind {topic} is __________.", [], topic
    if kind == "True or False":
        return f"True or False: {topic} is relevant to the study of {subject}.", [], "True. Explain how it relates to the subject."
    if kind == "Programming":
        return (
            f"Write a {level}-level program that demonstrates {topic}. Include comments and briefly explain your approach.",
            [],
            f"Expected solution should correctly demonstrate {topic}, handle the stated requirements, and include a clear explanation.",
        )
    if kind == "Long Answer":
        return (
            f"Explain {topic} in detail. Include its key principles, a relevant example, and its significance in {subject}.",
            [],
            f"Key points: accurate definition of {topic}; explanation of core principles; relevant example; significance to {subject}; clear organization.",
        )
    return (
        f"Describe {topic} and give one relevant example.",
        [],
        f"Expected answer: a correct description of {topic} and one appropriate example.",
    )


def call_llm(data, total_marks, selected_types):
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return None
    endpoint = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    prompt = {
        "instruction": (
            "Create an original exam paper and teacher answer key from the provided syllabus. "
            "Return JSON only with a questions array. Avoid duplicate questions. Match difficulty, "
            "types, and marks. Preserve the exact number of questions and total marks."
        ),
        "paper": data,
        "question_types": selected_types,
        "required_total_marks": total_marks,
        "required_question_count": int(data["number_of_questions"]),
        "schema": {
            "questions": [
                {
                    "type": "one selected type",
                    "text": "question text",
                    "options": ["only for MCQ"],
                    "answer": "teacher answer",
                    "marks": "positive integer",
                    "section": "Section A",
                }
            ]
        },
    }
    body = json.dumps(
        {
            "model": model,
            "temperature": 0.6,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "You write accurate, unambiguous educational assessments."},
                {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
            ],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{endpoint}/chat/completions",
        data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            result = json.loads(response.read().decode("utf-8"))
        content = result["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        return parsed.get("questions")
    except (urllib.error.URLError, TimeoutError, KeyError, IndexError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"AI generation failed: {exc}") from exc


def build_questions(data, marks_total, selected_types):
    count = int(data["number_of_questions"])
    section_count = data["sections"]
    topic_text = data["syllabus"]
    topics = [part.strip(" \t-*") for part in re.split(r"[\n,;]+", topic_text) if part.strip(" \t-*")]
    if not topics:
        topics = [data["subject"]]
    ai_questions = call_llm(data, marks_total, selected_types)
    if ai_questions is not None:
        if not isinstance(ai_questions, list) or len(ai_questions) != count:
            raise RuntimeError("AI returned an unexpected number of questions. Please try again.")
        questions = []
        seen = set()
        for i, item in enumerate(ai_questions):
            if not isinstance(item, dict):
                raise RuntimeError("AI returned a malformed question. Please try again.")
            kind = item.get("type")
            text = str(item.get("text", "")).strip()
            try:
                marks = int(item.get("marks"))
            except (TypeError, ValueError):
                marks = 0
            signature = re.sub(r"\W+", "", text.lower())
            if kind not in selected_types or not text or marks < 1 or signature in seen:
                raise RuntimeError("AI returned invalid or duplicate questions. Please try again.")
            seen.add(signature)
            questions.append(
                {
                    "id": secrets.token_hex(6),
                    "number": i + 1,
                    "type": kind,
                    "text": text,
                    "options": item.get("options") if isinstance(item.get("options"), list) else [],
                    "answer": str(item.get("answer", "")).strip(),
                    "marks": marks,
                    "section": f"Section {chr(65 + min(i * section_count // count, section_count - 1))}",
                }
            )
        # Normalize to a deterministic exact distribution so the paper never exceeds its declared marks.
        base, remainder = divmod(marks_total, count)
        for i, question in enumerate(questions):
            question["marks"] = base + (1 if i < remainder else 0)
        return questions

    base, remainder = divmod(marks_total, count)
    questions = []
    seen = set()
    for i in range(count):
        marks = base + (1 if i < remainder else 0)
        kind = selected_types[i % len(selected_types)]
        topic = topics[i % len(topics)]
        text, options, answer = fallback_question(
            topic, kind, marks, data["difficulty"], i, data["subject"]
        )
        # Keep prompts distinct when a syllabus has fewer topics than requested questions.
        if text in seen:
            text = f"{text} (Question {i + 1})"
        seen.add(text)
        questions.append(
            {
                "id": secrets.token_hex(6),
                "number": i + 1,
                "type": kind,
                "text": text,
                "options": options,
                "answer": answer,
                "marks": marks,
                "section": f"Section {chr(65 + min(i * section_count // count, section_count - 1))}",
            }
        )
    return questions


def validate_paper(data):
    if not isinstance(data, dict):
        raise ValueError("Submit a valid question paper form.")
    fields = {
        "institution": ("Institution name", 120),
        "exam_name": ("Examination name", 120),
        "course": ("Course / branch", 120),
        "semester": ("Semester / year", 60),
        "subject": ("Subject name", 120),
        "subject_code": ("Subject code", 40),
        "syllabus": ("Syllabus / topics", 12000),
    }
    clean = {}
    for key, (label, maximum) in fields.items():
        clean[key] = clean_text(data.get(key), label, maximum, required=key != "subject_code")
    try:
        count = int(data.get("number_of_questions"))
        total_marks = int(data.get("total_marks"))
        duration = int(data.get("duration"))
        section_count = int(data.get("sections", 3))
    except (TypeError, ValueError):
        raise ValueError("Questions, total marks, duration, and sections must be whole numbers.")
    if not 1 <= count <= 100:
        raise ValueError("Number of questions must be between 1 and 100.")
    if not count <= total_marks <= 1000:
        raise ValueError("Total marks must be at least the question count and no more than 1000.")
    if not 1 <= duration <= 600:
        raise ValueError("Exam duration must be between 1 and 600 minutes.")
    if not 1 <= section_count <= min(3, count):
        raise ValueError("Choose between 1 and 3 sections, and no more than the question count.")
    difficulty = str(data.get("difficulty", "Medium"))
    if difficulty not in DIFFICULTIES:
        raise ValueError("Choose Easy, Medium, or Hard difficulty.")
    types = normalize_question_types(data.get("question_types"))
    clean.update(
        number_of_questions=count,
        total_marks=total_marks,
        duration=duration,
        sections=section_count,
        difficulty=difficulty,
        question_types=types,
        pattern=clean_text(data.get("pattern", ""), "Question paper pattern", 500, required=False),
    )
    return clean


@app.get("/api/dashboard")
@api_login_required
def dashboard():
    user = current_user()
    db = get_db()
    papers = db.execute(
        "SELECT id,title,payload,created_at FROM papers WHERE user_id=? ORDER BY id DESC LIMIT 6",
        (user["id"],),
    ).fetchall()
    question_count = db.execute(
        "SELECT COUNT(*) AS count FROM bank_questions WHERE user_id=?", (user["id"],)
    ).fetchone()["count"]
    paper_summaries = []
    subject_counts = db.execute(
        "SELECT json_extract(payload,'$.subject') AS subject, COUNT(*) AS count "
        "FROM papers WHERE user_id=? GROUP BY subject ORDER BY count DESC LIMIT 6",
        (user["id"],),
    ).fetchall()
    for paper in papers:
        payload = json.loads(paper["payload"])
        paper_summaries.append(
            {
                "id": paper["id"],
                "title": paper["title"],
                "subject": payload.get("subject", ""),
                "created_at": paper["created_at"],
                "total_marks": payload.get("total_marks", 0),
                "question_count": len(payload.get("questions", [])),
            }
        )
    total_papers = db.execute("SELECT COUNT(*) AS count FROM papers WHERE user_id=?", (user["id"],)).fetchone()["count"]
    total_questions = db.execute(
        "SELECT (SELECT COUNT(*) FROM bank_questions WHERE user_id=?) + "
        "(SELECT COUNT(*) FROM papers, json_each(papers.payload,'$.questions') WHERE user_id=?) AS count",
        (user["id"], user["id"]),
    ).fetchone()["count"]
    downloads = db.execute(
        """SELECT p.id,p.title,d.kind,d.format,d.downloaded_at AS created_at
           FROM download_history d JOIN papers p ON p.id=d.paper_id
           WHERE d.user_id=? ORDER BY d.id DESC LIMIT 5""",
        (user["id"],),
    ).fetchall()
    return jsonify(
        total_papers=total_papers,
        total_questions=total_questions,
        bank_questions=question_count,
        recent_papers=paper_summaries,
        subjects=[dict(row) for row in subject_counts],
        downloads=[dict(row) for row in downloads],
    )


@app.post("/api/papers/generate")
@api_login_required
def generate_paper():
    try:
        data = validate_paper(request.get_json(silent=True))
        questions = build_questions(data, data["total_marks"], data["question_types"])
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except RuntimeError as exc:
        app.logger.exception("Question generation failed")
        return jsonify(error=str(exc)), 502
    if sum(question["marks"] for question in questions) != data["total_marks"]:
        return jsonify(error="Generated marks did not match the requested total. Please try again."), 502
    payload = {
        **data,
        "questions": questions,
        "instructions": [
            "Answer all questions.",
            "Figures in the right margin indicate marks.",
            "Write answers clearly and show your working where applicable.",
        ],
    }
    title = f"{data['exam_name']} · {data['subject']}"
    cursor = get_db().execute(
        "INSERT INTO papers(user_id,title,payload,created_at) VALUES(?,?,?,?)",
        (current_user()["id"], title, json.dumps(payload, ensure_ascii=False), now_iso()),
    )
    get_db().commit()
    return jsonify(id=cursor.lastrowid, paper=paper_response(payload)), 201


def owned_paper(paper_id):
    return get_db().execute(
        "SELECT * FROM papers WHERE id=? AND user_id=?", (paper_id, current_user()["id"])
    ).fetchone()


def paper_response(payload):
    visible = json.loads(json.dumps(payload))
    if current_user()["role"] != "teacher":
        for question in visible.get("questions", []):
            question.pop("answer", None)
    return visible


@app.get("/api/papers")
@api_login_required
def list_papers():
    rows = get_db().execute(
        "SELECT id,title,payload,created_at FROM papers WHERE user_id=? ORDER BY id DESC",
        (current_user()["id"],),
    ).fetchall()
    return jsonify(
        papers=[
            {
                "id": row["id"],
                "title": row["title"],
                "subject": json.loads(row["payload"]).get("subject", ""),
                "created_at": row["created_at"],
            }
            for row in rows
        ]
    )


@app.get("/api/papers/<int:paper_id>")
@api_login_required
def get_paper(paper_id):
    row = owned_paper(paper_id)
    if row is None:
        return jsonify(error="Question paper not found."), 404
    return jsonify(id=row["id"], paper=paper_response(json.loads(row["payload"])), created_at=row["created_at"])


@app.put("/api/papers/<int:paper_id>")
@api_login_required
def update_paper(paper_id):
    row = owned_paper(paper_id)
    if row is None:
        return jsonify(error="Question paper not found."), 404
    data = request.get_json(silent=True) or {}
    payload = json.loads(row["payload"])
    incoming = data.get("questions")
    if not isinstance(incoming, list) or not 1 <= len(incoming) <= 100:
        return jsonify(error="Paper questions are invalid."), 400
    original_questions = {question["id"]: question for question in payload["questions"]}
    normalized = []
    for i, question in enumerate(incoming):
        if not isinstance(question, dict):
            return jsonify(error="Each question must be valid."), 400
        original = original_questions.get(str(question.get("id", "")))
        if original is None:
            return jsonify(error=f"Question {i + 1} is not part of this paper."), 400
        text = str(question.get("text", "")).strip()
        answer = (
            original.get("answer", "")
            if current_user()["role"] != "teacher"
            else str(question.get("answer", "")).strip()
        )
        try:
            marks = int(question.get("marks"))
        except (TypeError, ValueError):
            return jsonify(error=f"Question {i + 1} has invalid marks."), 400
        if not text or len(text) > 2000 or marks < 1:
            return jsonify(error=f"Question {i + 1} needs text and positive marks."), 400
        normalized.append({**original, "text": text, "answer": answer, "marks": marks, "number": i + 1})
    if sum(q["marks"] for q in normalized) != payload["total_marks"]:
        return jsonify(error="Question marks must add up to the paper's maximum marks."), 400
    signatures = [re.sub(r"\W+", "", q["text"].lower()) for q in normalized]
    if len(signatures) != len(set(signatures)):
        return jsonify(error="Question text must not contain duplicates."), 400
    payload["questions"] = normalized
    payload["number_of_questions"] = len(normalized)
    get_db().execute("UPDATE papers SET payload=? WHERE id=?", (json.dumps(payload, ensure_ascii=False), paper_id))
    get_db().commit()
    return jsonify(id=paper_id, paper=paper_response(payload))


@app.delete("/api/papers/<int:paper_id>")
@api_login_required
def delete_paper(paper_id):
    cursor = get_db().execute("DELETE FROM papers WHERE id=? AND user_id=?", (paper_id, current_user()["id"]))
    get_db().commit()
    if not cursor.rowcount:
        return jsonify(error="Question paper not found."), 404
    return jsonify(ok=True)


@app.post("/api/papers/<int:paper_id>/regenerate/<question_id>")
@api_login_required
def regenerate_question(paper_id, question_id):
    row = owned_paper(paper_id)
    if row is None:
        return jsonify(error="Question paper not found."), 404
    payload = json.loads(row["payload"])
    index = next(
        (i for i, question in enumerate(payload["questions"]) if question["id"] == question_id),
        -1,
    )
    if index < 0:
        return jsonify(error="Question not found."), 404
    old = payload["questions"][index]
    topics = [part.strip(" \t-*") for part in re.split(r"[\n,;]+", payload["syllabus"]) if part.strip(" \t-*")]
    topic = topics[(index + 1) % len(topics)] if topics else payload["subject"]
    text, options, answer = fallback_question(
        topic, old["type"], old["marks"], payload["difficulty"], index + 1, payload["subject"]
    )
    if text == old["text"]:
        text = f"{text} (Alternative question)"
    old.update(text=text, options=options, answer=answer)
    get_db().execute("UPDATE papers SET payload=? WHERE id=?", (json.dumps(payload), paper_id))
    get_db().commit()
    visible = dict(old)
    if current_user()["role"] != "teacher":
        visible.pop("answer", None)
    return jsonify(question=visible)


@app.route("/api/questions", methods=["GET", "POST"])
@api_login_required
def question_bank():
    db = get_db()
    user_id = current_user()["id"]
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        try:
            subject = clean_text(data.get("subject"), "Subject", 120)
            unit = clean_text(data.get("unit"), "Unit / topic", 120, required=False)
            question = clean_text(data.get("question"), "Question", 2000)
            answer = clean_text(data.get("answer"), "Answer", 4000, required=False)
            qtype = str(data.get("type", "Short Answer"))
            difficulty = str(data.get("difficulty", "Medium"))
            marks = int(data.get("marks", 1))
            if qtype not in QUESTION_TYPES or difficulty not in DIFFICULTIES:
                raise ValueError("Choose a valid question type and difficulty.")
            if not 1 <= marks <= 100:
                raise ValueError("Marks must be between 1 and 100.")
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        cursor = db.execute(
            """INSERT INTO bank_questions(user_id,subject,unit,question,type,marks,difficulty,answer,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (user_id, subject, unit, question, qtype, marks, difficulty, answer, now_iso()),
        )
        db.commit()
        return jsonify(id=cursor.lastrowid), 201

    filters = ["user_id=?"]
    values = [user_id]
    for query_key, column in (("subject", "subject"), ("unit", "unit"), ("difficulty", "difficulty")):
        value = request.args.get(query_key, "").strip()
        if value:
            filters.append(f"{column} LIKE ?")
            values.append(f"%{value}%")
    if request.args.get("marks"):
        try:
            filters.append("marks=?")
            values.append(int(request.args["marks"]))
        except ValueError:
            return jsonify(error="Marks filter must be a whole number."), 400
    search = request.args.get("search", "").strip()
    if search:
        filters.append("(question LIKE ? OR answer LIKE ? OR subject LIKE ?)")
        values.extend([f"%{search}%"] * 3)
    rows = db.execute(
        f"SELECT * FROM bank_questions WHERE {' AND '.join(filters)} ORDER BY created_at DESC LIMIT 200",
        values,
    ).fetchall()
    return jsonify(questions=[dict(row) for row in rows])


@app.route("/api/questions/<int:question_id>", methods=["PUT", "DELETE"])
@api_login_required
def modify_bank_question(question_id):
    db = get_db()
    existing = db.execute(
        "SELECT * FROM bank_questions WHERE id=? AND user_id=?", (question_id, current_user()["id"])
    ).fetchone()
    if not existing:
        return jsonify(error="Question not found."), 404
    if request.method == "DELETE":
        db.execute("DELETE FROM bank_questions WHERE id=?", (question_id,))
        db.commit()
        return jsonify(ok=True)
    data = request.get_json(silent=True) or {}
    try:
        subject = clean_text(data.get("subject"), "Subject", 120)
        unit = clean_text(data.get("unit"), "Unit / topic", 120, required=False)
        question = clean_text(data.get("question"), "Question", 2000)
        answer = clean_text(data.get("answer"), "Answer", 4000, required=False)
        qtype = str(data.get("type", "Short Answer"))
        difficulty = str(data.get("difficulty", "Medium"))
        marks = int(data.get("marks", 1))
        if qtype not in QUESTION_TYPES or difficulty not in DIFFICULTIES or not 1 <= marks <= 100:
            raise ValueError("Check question type, difficulty, and marks.")
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    db.execute(
        """UPDATE bank_questions SET subject=?,unit=?,question=?,type=?,marks=?,difficulty=?,answer=?
           WHERE id=?""",
        (subject, unit, question, qtype, marks, difficulty, answer, question_id),
    )
    db.commit()
    return jsonify(ok=True)


@app.post("/api/extract")
@api_login_required
def extract_syllabus():
    upload = request.files.get("file")
    if not upload or not upload.filename:
        return jsonify(error="Choose a syllabus file first."), 400
    filename = secure_filename(upload.filename)
    extension = Path(filename).suffix.lower()
    try:
        if extension == ".txt":
            text = upload.read().decode("utf-8-sig")
        elif extension == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(upload)
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        elif extension == ".docx":
            from docx import Document

            document = Document(upload)
            text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        else:
            return jsonify(error="Upload a .txt, .pdf, or .docx syllabus."), 400
    except ImportError:
        return jsonify(error="Document extraction dependency is not installed. Run pip install -r requirements.txt."), 503
    except Exception as exc:
        app.logger.exception("Unable to extract syllabus")
        return jsonify(error=f"Could not read that file: {exc}"), 400
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        return jsonify(error="No readable text was found in that file."), 400
    return jsonify(text=text[:12000])


def add_pdf_text(canvas, text, x, y, max_width=520, font="Helvetica", size=10, line_height=15):
    from reportlab.lib.utils import simpleSplit

    canvas.setFont(font, size)
    for line in simpleSplit(str(text), font, size, max_width):
        if y < 55:
            canvas.showPage()
            canvas.setFont(font, size)
            y = 790
        canvas.drawString(x, y, line)
        y -= line_height
    return y


def make_export(payload, kind, file_format):
    answer_key = kind == "key"
    title = "Answer Key" if answer_key else "Question Paper"
    if file_format == "pdf":
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas

        output = io.BytesIO()
        pdf = canvas.Canvas(output, pagesize=letter)
        y = 755
        pdf.setFont("Helvetica-Bold", 17)
        pdf.drawCentredString(306, y, payload["institution"])
        y -= 28
        pdf.setFont("Helvetica-Bold", 13)
        pdf.drawCentredString(306, y, payload["exam_name"])
        y -= 26
        y = add_pdf_text(pdf, f"{payload['subject']} ({payload.get('subject_code') or '—'})", 46, y, font="Helvetica-Bold")
        y = add_pdf_text(pdf, f"{payload['course']} · {payload['semester']} · {payload['duration']} minutes · {payload['total_marks']} marks", 46, y)
        y -= 10
        if answer_key:
            y = add_pdf_text(pdf, "TEACHER ANSWER KEY", 46, y, font="Helvetica-Bold", size=12)
        else:
            y = add_pdf_text(pdf, "GENERAL INSTRUCTIONS", 46, y, font="Helvetica-Bold")
            for instruction in payload.get("instructions", []):
                y = add_pdf_text(pdf, f"• {instruction}", 55, y)
        current_section = None
        for question in payload["questions"]:
            if question["section"] != current_section:
                y -= 8
                y = add_pdf_text(pdf, question["section"], 46, y, font="Helvetica-Bold", size=12)
                current_section = question["section"]
            label = f"{question['number']}. "
            content = question["answer"] if answer_key else question["text"]
            y = add_pdf_text(pdf, f"{label}{content} ({question['marks']} marks)", 56, y)
            if not answer_key:
                for index, option in enumerate(question.get("options", [])):
                    y = add_pdf_text(pdf, f"    {chr(65 + index)}. {option}", 60, y)
            elif question.get("options"):
                y = add_pdf_text(pdf, f"Correct option: {question['options'][0]}", 60, y)
        pdf.save()
        output.seek(0)
        return output, "application/pdf", ".pdf", title
    if file_format == "docx":
        from docx import Document

        document = Document()
        document.add_heading(payload["institution"], 0)
        document.add_heading(payload["exam_name"], 1)
        document.add_paragraph(f"{payload['subject']} ({payload.get('subject_code') or '—'})")
        document.add_paragraph(
            f"{payload['course']} | {payload['semester']} | {payload['duration']} minutes | {payload['total_marks']} marks"
        )
        document.add_heading(title if answer_key else "General Instructions", 2)
        if answer_key:
            document.add_paragraph("For teacher use only.")
        else:
            for instruction in payload.get("instructions", []):
                document.add_paragraph(instruction, style="List Bullet")
        current_section = None
        for question in payload["questions"]:
            if current_section != question["section"]:
                document.add_heading(question["section"], 2)
                current_section = question["section"]
            content = question["answer"] if answer_key else question["text"]
            document.add_paragraph(f"{question['number']}. {content} ({question['marks']} marks)")
            if not answer_key:
                for index, option in enumerate(question.get("options", [])):
                    document.add_paragraph(f"{chr(65 + index)}. {option}")
            elif question.get("options"):
                document.add_paragraph(f"Correct option: {question['options'][0]}")
        output = io.BytesIO()
        document.save(output)
        output.seek(0)
        return output, "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx", title
    raise ValueError("Unsupported export format.")


@app.get("/api/papers/<int:paper_id>/export/<kind>/<file_format>")
@api_login_required
def export_paper(paper_id, kind, file_format):
    row = owned_paper(paper_id)
    if not row:
        return jsonify(error="Question paper not found."), 404
    if kind not in {"paper", "key"} or file_format not in {"pdf", "docx"}:
        return jsonify(error="Choose a supported export format."), 400
    if kind == "key" and current_user()["role"] != "teacher":
        return jsonify(error="Only teacher accounts can download the answer key."), 403
    try:
        output, mimetype, extension, title = make_export(json.loads(row["payload"]), kind, file_format)
    except ImportError as exc:
        return jsonify(error=f"Export dependency is not installed: {exc.name}. Run pip install -r requirements.txt."), 503
    get_db().execute(
        "INSERT INTO download_history(user_id,paper_id,kind,format,downloaded_at) VALUES(?,?,?,?,?)",
        (current_user()["id"], paper_id, kind, file_format, now_iso()),
    )
    get_db().commit()
    filename = secure_filename(f"{title}-{row['id']}{extension}")
    return send_file(output, mimetype=mimetype, as_attachment=True, download_name=filename)


with app.app_context():
    init_db()


if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "5000")), debug=os.environ.get("APP_ENV") == "development")
