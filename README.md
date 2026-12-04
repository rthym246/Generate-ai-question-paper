# PaperPilot — AI-Based Question Paper Generator

A responsive question-paper workspace built with Flask, SQLite, and vanilla JavaScript. User accounts, generated papers, and question-bank entries are stored locally in SQLite.

## Run locally

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:FLASK_SECRET_KEY = "replace-with-a-long-random-secret"
python app.py
```

Open http://127.0.0.1:5000. The database is created as `question_papers.sqlite3` the first time the app starts.

## Run the Streamlit interface

After installing the requirements, run:

```powershell
python -m streamlit run streamlitapp.py
```

Open http://localhost:8501 to generate and download question papers.

## AI provider

Without an API key the app uses its built-in syllabus-driven generator, so the complete flow works offline. To use an OpenAI-compatible chat-completions provider, configure:

```powershell
$env:OPENAI_API_KEY = "your-key"
$env:OPENAI_MODEL = "gpt-4o-mini"
# Optional for a compatible provider:
$env:OPENAI_BASE_URL = "https://api.openai.com/v1"
```

The configured provider is called on paper generation. If it errors or returns invalid questions, the app reports the failure instead of silently substituting local output.

## Features

- Teacher and student registration, sign-in, session-protected APIs, password reset tokens, and profile-aware answer-key access.
- Paper generation with validated marks, question count, syllabus topics, question types, difficulty, sections, and duration.
- Edit, delete, regenerate, save, reopen, print, and export papers as PDF or Word.
- Searchable and filterable personal question bank with add/edit/delete.
- Syllabus extraction from TXT, PDF, and DOCX.
- Dashboard stats, recent papers, subjects, and saved-paper history.

In development mode, the forgot-password response provides a one-time reset token for local testing. In production, connect that flow to an email sender and set `APP_ENV=production`, `FLASK_SECRET_KEY`, and `COOKIE_SECURE=true` when served over HTTPS.
