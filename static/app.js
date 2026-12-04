(() => {
  const app = document.getElementById("app");
  const toast = document.getElementById("toast");
  const state = {
    user: null,
    csrf: "",
    page: "dashboard",
    paperId: null,
    paper: null,
    previewKind: "paper",
    papers: [],
    bank: [],
    bankFilters: { search: "", subject: "", unit: "", marks: "", difficulty: "" },
    editingQuestion: null,
    toastTimer: null,
  };
  const questionTypes = ["MCQ", "Short Answer", "Long Answer", "Fill in the Blanks", "True or False", "Programming"];
  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
  const dateLabel = (value) => {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? "" : date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  };
  const initials = (name) => String(name || "U").split(/\s+/).slice(0, 2).map((part) => part[0] || "").join("").toUpperCase();

  function showToast(message, isError = false) {
    toast.textContent = message;
    toast.className = `toast show${isError ? " error" : ""}`;
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => { toast.className = "toast"; }, 3600);
  }

  async function api(url, options = {}) {
    const headers = new Headers(options.headers || {});
    if (!(options.body instanceof FormData) && options.body !== undefined) headers.set("Content-Type", "application/json");
    if (!["GET", "HEAD"].includes((options.method || "GET").toUpperCase()) && state.csrf) {
      headers.set("X-CSRF-Token", state.csrf);
    }
    const response = await fetch(url, { credentials: "same-origin", ...options, headers });
    const contentType = response.headers.get("content-type") || "";
    const data = contentType.includes("application/json") ? await response.json() : null;
    if (response.status === 401 && state.user) {
      state.user = null;
      state.paper = null;
      renderAuth("login");
    }
    if (!response.ok) throw new Error(data?.error || `Request failed (${response.status}).`);
    return data;
  }

  function authArt() {
    return `<section class="auth-art">
      <div class="auth-brand"><span class="brand-mark">P</span><span>PaperPilot</span></div>
      <div><h1>Better papers.<br>Less busywork.</h1><p>Build thoughtful, balanced exams from your syllabus in minutes. Spend more time teaching and less time formatting.</p></div>
      <div class="art-foot">A smarter workspace for educators and learners.</div>
    </section>`;
  }

  function renderAuth(mode, message = "") {
    state.user = null;
    const titles = {
      login: ["Welcome back", "Sign in to pick up where you left off."],
      register: ["Create your workspace", "Join PaperPilot and start building better assessments."],
      forgot: ["Reset your password", "Enter your account email and we’ll prepare a reset link."],
      reset: ["Choose a new password", "Use the reset token provided for your account."],
    };
    const [title, subtitle] = titles[mode] || titles.login;
    let fields = "";
    if (mode === "login") {
      fields = `<div class="field"><label for="email">Email address</label><input id="email" name="email" type="email" autocomplete="email" required></div>
        <div class="field"><label for="password">Password</label><input id="password" name="password" type="password" autocomplete="current-password" required></div>
        <div style="text-align:right;margin-top:-4px"><button class="link-button" type="button" data-auth="forgot">Forgot password?</button></div>`;
    } else if (mode === "register") {
      fields = `<div class="field"><label for="name">Full name</label><input id="name" name="name" autocomplete="name" minlength="2" maxlength="80" required></div>
        <div class="field"><label for="email">Email address</label><input id="email" name="email" type="email" autocomplete="email" required></div>
        <div class="field"><label for="password">Password</label><input id="password" name="password" type="password" minlength="8" autocomplete="new-password" required><span class="field-help">At least 8 characters.</span></div>
        <div class="field"><label for="role">I’m joining as</label><select id="role" name="role"><option value="teacher">Teacher</option><option value="student">Student</option></select></div>`;
    } else if (mode === "forgot") {
      fields = `<div class="field"><label for="email">Account email</label><input id="email" name="email" type="email" autocomplete="email" required></div>`;
    } else {
      fields = `<div class="field"><label for="token">Reset token</label><input id="token" name="token" required autocomplete="one-time-code"></div>
        <div class="field"><label for="password">New password</label><input id="password" name="password" type="password" minlength="8" autocomplete="new-password" required></div>`;
    }
    const submitLabel = { login: "Sign in", register: "Create account", forgot: "Get reset instructions", reset: "Update password" }[mode];
    app.innerHTML = `<main class="auth-layout">${authArt()}<section class="auth-panel">
      <h2>${title}</h2><p>${subtitle}</p>${message ? `<div class="aside-note" style="margin-bottom:16px">${esc(message)}</div>` : ""}
      <form id="auth-form" class="data-grid">${fields}<button class="button" type="submit">${submitLabel}</button></form>
      <div class="auth-switch">${mode === "login"
        ? `New to PaperPilot? <button class="link-button" data-auth="register">Create account</button>`
        : mode === "register" ? `Already have an account? <button class="link-button" data-auth="login">Sign in</button>`
          : `<button class="link-button" data-auth="login">Back to sign in</button>`}</div>
    </section></main>`;
    app.querySelectorAll("[data-auth]").forEach((button) => button.addEventListener("click", () => renderAuth(button.dataset.auth)));
    app.querySelector("#auth-form").addEventListener("submit", (event) => submitAuth(event, mode));
  }

  async function submitAuth(event, mode) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form));
    const endpoint = { login: "/api/auth/login", register: "/api/auth/register", forgot: "/api/auth/forgot", reset: "/api/auth/reset" }[mode];
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      const result = await api(endpoint, { method: "POST", body: JSON.stringify(values) });
      if (mode === "login" || mode === "register") {
        state.user = result.user;
        state.csrf = result.csrf;
        await navigate("dashboard");
      } else if (mode === "forgot") {
        const tokenMessage = result.development_token
          ? `Local development reset token: ${result.development_token}`
          : result.message;
        renderAuth("reset", tokenMessage);
        const tokenInput = document.getElementById("token");
        if (result.development_token && tokenInput) tokenInput.value = result.development_token;
      } else {
        renderAuth("login", result.message);
      }
    } catch (error) {
      showToast(error.message, true);
    } finally {
      if (button.isConnected) button.disabled = false;
    }
  }

  const navItems = [
    ["dashboard", "⌂", "Dashboard"],
    ["generate", "✦", "Generate paper"],
    ["papers", "▤", "My papers"],
    ["bank", "▦", "Question bank"],
  ];

  function shell(content, title) {
    app.innerHTML = `<div class="app-shell">
      <aside class="sidebar" id="sidebar">
        <div class="brand"><span class="brand-mark small">P</span><span>PaperPilot</span></div>
        <div class="nav-caption">Workspace</div>
        <nav class="nav-list">${navItems.map(([id, icon, label]) => `<button class="nav-item ${state.page === id ? "active" : ""}" data-page="${id}"><span class="nav-icon">${icon}</span>${label}</button>`).join("")}</nav>
        <div class="side-bottom"><div class="nav-caption">Account</div>
          <button class="nav-item" data-profile><span class="nav-icon">◉</span>My profile</button>
          <button class="nav-item" data-logout><span class="nav-icon">↪</span>Sign out</button>
          <div class="profile-mini"><span class="avatar">${esc(initials(state.user.name))}</span><div><strong>${esc(state.user.name)}</strong><small>${esc(state.user.role)}</small></div></div>
        </div>
      </aside>
      <main class="main-area"><header class="topbar"><div style="display:flex;align-items:center;gap:12px"><button class="mobile-menu" data-menu aria-label="Toggle navigation">☰</button><span class="top-title">${esc(title)}</span></div>
        <div class="top-actions"><span class="avatar">${esc(initials(state.user.name))}</span></div></header>
        <div class="content">${content}</div>
      </main>
    </div>`;
    app.querySelectorAll("[data-page]").forEach((button) => button.addEventListener("click", () => navigate(button.dataset.page)));
    app.querySelector("[data-menu]").addEventListener("click", () => app.querySelector("#sidebar").classList.toggle("open"));
    app.querySelector("[data-logout]").addEventListener("click", async () => {
      try { await api("/api/auth/logout", { method: "POST", body: "{}" }); } catch { /* session may have expired */ }
      state.user = null;
      state.csrf = "";
      renderAuth("login");
    });
    app.querySelector("[data-profile]").addEventListener("click", () => openProfile());
  }

  async function navigate(page) {
    state.page = page;
    if (page === "dashboard") return renderDashboard();
    if (page === "generate") return renderGenerate();
    if (page === "papers") return renderPapers();
    if (page === "bank") return renderBank();
  }

  async function renderDashboard() {
    try {
      const data = await api("/api/dashboard");
      const subjects = data.subjects.length
        ? data.subjects.map((subject) => `<div class="subject-row"><span>${esc(subject.subject || "Untitled subject")}</span><span>${subject.count} paper${subject.count === 1 ? "" : "s"}</span></div>`).join("")
        : `<div class="empty-state">Your subjects will show up here.</div>`;
      const rows = data.recent_papers.length
        ? data.recent_papers.map((paper) => `<tr><td><span class="table-title">${esc(paper.title)}</span><br><span style="color:#8a96a9">${esc(paper.subject)}</span></td><td>${paper.question_count}</td><td>${paper.total_marks}</td><td>${dateLabel(paper.created_at)}</td><td><button class="button secondary small" data-open-paper="${paper.id}">Open</button></td></tr>`).join("")
        : `<tr><td colspan="5"><div class="empty-state"><strong>No papers yet</strong>Generate your first paper to see it here.</div></td></tr>`;
      shell(`<div class="page-heading"><div><div class="eyebrow">Your workspace</div><h1>Good ${greeting()}, ${esc(state.user.name.split(" ")[0])} 👋</h1><p>Everything you need to create a great exam, in one place.</p></div><button class="button" data-generate>＋ Generate new paper</button></div>
        <section class="stats-grid">
          ${statCard("Question papers", data.total_papers, "Created in your workspace", "▤")}
          ${statCard("Questions available", data.total_questions, "In your papers and question bank", "◈")}
          ${statCard("Question bank", data.bank_questions, "Questions saved for reuse", "▦")}
          ${statCard("Subjects", data.subjects.length, "Across your recent papers", "◎")}
        </section>
        <div class="dashboard-grid"><section class="panel"><div class="panel-heading"><div><h3>Recent question papers</h3><p>Your latest saved assessments</p></div><button class="link-button" data-view-papers>View all</button></div><div class="table-wrap"><table><thead><tr><th>Paper</th><th>Questions</th><th>Marks</th><th>Created</th><th></th></tr></thead><tbody>${rows}</tbody></table></div></section>
          <section class="panel"><div class="panel-heading"><div><h3>Your subjects</h3><p>Most active subjects</p></div></div><div class="subject-list">${subjects}</div><div style="height:16px"></div><div class="panel-heading"><div><h3>Download history</h3><p>Recently generated papers</p></div></div>${data.downloads.length ? data.downloads.slice(0, 3).map((item) => `<div class="subject-row" style="margin-top:11px"><span>${esc(item.title)}</span><span>${dateLabel(item.created_at)}</span></div>`).join("") : `<div class="empty-state">No papers downloaded yet.</div>`}</section></div>`, "Dashboard");
      app.querySelector("[data-generate]").addEventListener("click", () => navigate("generate"));
      app.querySelector("[data-view-papers]").addEventListener("click", () => navigate("papers"));
      app.querySelectorAll("[data-open-paper]").forEach((button) => button.addEventListener("click", () => openPaper(Number(button.dataset.openPaper))));
    } catch (error) { showToast(error.message, true); }
  }

  function greeting() {
    const hour = new Date().getHours();
    return hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening";
  }

  function statCard(label, value, note, icon) {
    return `<article class="stat-card"><div class="stat-head"><span>${label}</span><span class="stat-icon">${icon}</span></div><div class="stat-value">${Number(value).toLocaleString()}</div><div class="stat-note">${note}</div></article>`;
  }

  function renderGenerate() {
    shell(`<div class="page-heading"><div><div class="eyebrow">Paper builder</div><h1>Generate a question paper</h1><p>Set your exam requirements and create a balanced paper from your syllabus.</p></div></div>
      <form id="generate-form" class="form-layout">
        <div>
          <section class="form-card"><h3>Examination details</h3><p class="section-hint">These details will appear at the top of your paper.</p>
            <div class="field-grid">
              ${field("institution", "Institution name", "e.g. Northstar University", "text", "required")}
              ${field("exam_name", "Examination name", "e.g. End Semester Examination", "text", "required")}
              ${field("course", "Course / branch", "e.g. B.Tech Computer Science", "text", "required")}
              ${field("semester", "Semester / year", "e.g. Semester IV", "text", "required")}
              ${field("subject", "Subject name", "e.g. Data Structures", "text", "required")}
              ${field("subject_code", "Subject code", "e.g. CS204", "text", "")}
            </div>
          </section>
          <section class="form-card"><h3>Syllabus & topics</h3><p class="section-hint">Add units, concepts, or paste syllabus text. Separate topics with a new line or comma.</p>
            <div class="field-grid"><div class="field full"><label for="syllabus">Syllabus / topics</label><textarea id="syllabus" name="syllabus" maxlength="12000" placeholder="Unit 1: Arrays, linked lists, stacks&#10;Unit 2: Trees, graph traversal&#10;Unit 3: Sorting and searching algorithms" required></textarea></div>
              <div class="field full"><label for="syllabus-file">Or extract text from a file</label><input id="syllabus-file" type="file" accept=".txt,.pdf,.docx"><span class="field-help">TXT, PDF, or DOCX · 10 MB maximum</span></div>
            </div>
          </section>
          <section class="form-card"><h3>Paper structure</h3><p class="section-hint">The generator allocates marks evenly and distributes any remainder across the first questions.</p>
            <div class="field-grid three">
              ${field("number_of_questions", "Number of questions", "10", "number", 'min="1" max="100" required')}
              ${field("total_marks", "Total marks", "50", "number", 'min="1" max="1000" required')}
              ${field("duration", "Exam duration (minutes)", "180", "number", 'min="1" max="600" required')}
              <div class="field"><label for="difficulty">Difficulty level</label><select id="difficulty" name="difficulty"><option>Easy</option><option selected>Medium</option><option>Hard</option></select></div>
              ${field("sections", "Number of sections", "3", "number", 'min="1" max="3" value="3" required')}
              <div class="field"><label for="pattern">Question paper pattern</label><input id="pattern" name="pattern" placeholder="e.g. Answer all questions"></div>
              <div class="field full"><label>Question types</label><div class="check-grid">${questionTypes.map((type, i) => `<label class="check-chip"><input type="checkbox" name="question_types" value="${esc(type)}" ${i < 3 ? "checked" : ""}>${esc(type)}</label>`).join("")}</div></div>
            </div>
          </section>
          <button class="button" type="submit" style="min-width:190px">✦ Generate question paper</button>
        </div>
        <aside class="generate-aside"><div class="aside-note"><strong>Designed for balanced exams</strong>Your total marks must be at least your question count. Each question receives a positive mark allocation, with remaining marks distributed from the top.</div><div class="aside-note" style="margin-top:12px"><strong>AI-assisted generation</strong>Questions follow the syllabus topics and chosen types. Configure an AI provider for richer subject-specific questions.</div></aside>
      </form>`, "Generate paper");
    const form = app.querySelector("#generate-form");
    form.addEventListener("submit", generateSubmit);
    const countInput = form.querySelector('[name="number_of_questions"]');
    const sectionsInput = form.querySelector('[name="sections"]');
    countInput.addEventListener("input", () => {
      const maximumSections = Math.max(1, Math.min(3, Number(countInput.value) || 1));
      sectionsInput.max = maximumSections;
      if (Number(sectionsInput.value) > maximumSections) sectionsInput.value = maximumSections;
    });
    app.querySelector("#syllabus-file").addEventListener("change", extractSyllabus);
  }

  function field(name, label, placeholder, type = "text", attributes = "") {
    const valueAttr = attributes.match(/value="[^"]*"/)?.[0] || "";
    const rest = attributes.replace(/value="[^"]*"/, "");
    return `<div class="field"><label for="${name}">${label}</label><input id="${name}" name="${name}" type="${type}" placeholder="${esc(placeholder)}" ${valueAttr} ${rest}></div>`;
  }

  async function extractSyllabus(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    const body = new FormData();
    body.append("file", file);
    try {
      const result = await api("/api/extract", { method: "POST", body });
      app.querySelector("#syllabus").value = result.text;
      showToast("Syllabus text extracted.");
    } catch (error) { showToast(error.message, true); }
    event.target.value = "";
  }

  async function generateSubmit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form));
    values.question_types = [...form.querySelectorAll('[name="question_types"]:checked')].map((input) => input.value);
    for (const key of ["number_of_questions", "total_marks", "duration", "sections"]) values[key] = Number(values[key]);
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    button.textContent = "Generating your paper…";
    try {
      const result = await api("/api/papers/generate", { method: "POST", body: JSON.stringify(values) });
      state.paperId = result.id;
      state.paper = result.paper;
      state.previewKind = "paper";
      state.page = "preview";
      renderPreview();
      showToast("Question paper generated and saved.");
    } catch (error) {
      showToast(error.message, true);
      button.disabled = false;
      button.textContent = "✦ Generate question paper";
    }
  }

  async function renderPapers() {
    try {
      const data = await api("/api/papers");
      state.papers = data.papers;
      const rows = data.papers.length ? data.papers.map((paper) => `<tr><td><span class="table-title">${esc(paper.title)}</span></td><td>${esc(paper.subject)}</td><td>${dateLabel(paper.created_at)}</td><td><button class="button secondary small" data-open-paper="${paper.id}">Open</button></td><td><button class="button danger small" data-delete-paper="${paper.id}">Delete</button></td></tr>`).join("")
        : `<tr><td colspan="5"><div class="empty-state"><strong>No saved papers yet</strong>Create a paper to start your history.</div></td></tr>`;
      shell(`<div class="page-heading"><div><div class="eyebrow">Your library</div><h1>My question papers</h1><p>Open, export, or remove papers you have created.</p></div><button class="button" data-generate>＋ Generate paper</button></div>
        <section class="panel"><div class="table-wrap"><table><thead><tr><th>Paper</th><th>Subject</th><th>Created</th><th></th><th></th></tr></thead><tbody>${rows}</tbody></table></div></section>`, "My papers");
      app.querySelector("[data-generate]").addEventListener("click", () => navigate("generate"));
      app.querySelectorAll("[data-open-paper]").forEach((button) => button.addEventListener("click", () => openPaper(Number(button.dataset.openPaper))));
      app.querySelectorAll("[data-delete-paper]").forEach((button) => button.addEventListener("click", () => deletePaper(Number(button.dataset.deletePaper))));
    } catch (error) { showToast(error.message, true); }
  }

  async function openPaper(id) {
    try {
      const result = await api(`/api/papers/${id}`);
      state.paperId = result.id;
      state.paper = result.paper;
      state.previewKind = "paper";
      state.page = "preview";
      renderPreview();
    } catch (error) { showToast(error.message, true); }
  }

  async function deletePaper(id) {
    if (!window.confirm("Delete this saved paper? This cannot be undone.")) return;
    try {
      await api(`/api/papers/${id}`, { method: "DELETE", body: "{}" });
      showToast("Paper deleted.");
      renderPapers();
    } catch (error) { showToast(error.message, true); }
  }

  function renderPreview() {
    const paper = state.paper;
    if (!paper) return navigate("papers");
    const viewingKey = state.previewKind === "key" && state.user.role === "teacher";
    const grouped = [];
    paper.questions.forEach((question, index) => {
      question.number = index + 1;
      let section = grouped.find((entry) => entry.name === question.section);
      if (!section) { section = { name: question.section, questions: [] }; grouped.push(section); }
      section.questions.push(question);
    });
    const sections = grouped.map((section) => `<div class="paper-section">${esc(section.name)}</div>${section.questions.map((question) => renderQuestion(question, viewingKey)).join("")}`).join("");
    const keyControls = state.user.role === "teacher"
      ? `<button class="button secondary small" data-view-toggle>${viewingKey ? "View question paper" : "View answer key"}</button>`
      : "";
    const exportKind = viewingKey ? "key" : "paper";
    shell(`<div class="page-heading"><div><div class="eyebrow">${viewingKey ? "Teacher copy" : "Paper preview"}</div><h1>${viewingKey ? "Your answer key" : "Your question paper"}</h1><p>${viewingKey ? "Answer key is shown separately from the student paper." : "Make edits, save changes, and export a clean copy."}</p></div><button class="button secondary" data-back>← Back</button></div>
      <div class="toolbar"><button class="button" data-save>Save changes</button><button class="button secondary" data-export="${exportKind}/pdf">${viewingKey ? "Download key PDF" : "Download PDF"}</button><button class="button secondary" data-export="${exportKind}/docx">${viewingKey ? "Export key Word" : "Export Word"}</button>${keyControls}<button class="button secondary" data-print>Print ${viewingKey ? "answer key" : "paper"}</button>${viewingKey ? "" : `<button class="button subtle" data-add-bank>Save questions to bank</button>`}</div>
      <article class="paper-preview">
        <header class="paper-head"><h2>${esc(paper.institution)}</h2><h3>${esc(paper.exam_name)}</h3><div class="paper-meta"><span><strong>Course:</strong> ${esc(paper.course)}</span><span><strong>Semester:</strong> ${esc(paper.semester)}</span></div>
          <div class="paper-meta" style="margin-top:8px"><span><strong>Subject:</strong> ${esc(paper.subject)} ${paper.subject_code ? `(${esc(paper.subject_code)})` : ""}</span><span><strong>Duration:</strong> ${paper.duration} minutes</span><span><strong>Maximum marks:</strong> ${paper.total_marks}</span></div></header>
        ${viewingKey ? `<div class="instructions"><strong>TEACHER ANSWER KEY — NOT FOR STUDENT DISTRIBUTION</strong></div>` : `<div class="instructions"><strong>GENERAL INSTRUCTIONS</strong>${(paper.instructions || []).map((line) => `<div>• ${esc(line)}</div>`).join("")}${paper.pattern ? `<div>• ${esc(paper.pattern)}</div>` : ""}</div>`}
        ${sections}
      </article>`, "Question paper preview");
    app.querySelector("[data-back]").addEventListener("click", () => navigate("papers"));
    app.querySelector("[data-save]").addEventListener("click", savePaper);
    app.querySelector("[data-print]").addEventListener("click", () => window.print());
    app.querySelectorAll("[data-export]").forEach((button) => button.addEventListener("click", () => exportPaper(button.dataset.export)));
    app.querySelector("[data-view-toggle]")?.addEventListener("click", () => {
      state.previewKind = viewingKey ? "paper" : "key";
      renderPreview();
    });
    app.querySelector("[data-add-bank]")?.addEventListener("click", saveAllToBank);
    app.querySelectorAll("[data-edit-question]").forEach((button) => button.addEventListener("click", () => editQuestion(Number(button.dataset.editQuestion))));
    app.querySelectorAll("[data-delete-question]").forEach((button) => button.addEventListener("click", () => removeQuestion(Number(button.dataset.deleteQuestion))));
    app.querySelectorAll("[data-regenerate-question]").forEach((button) => button.addEventListener("click", () => regenerateQuestion(Number(button.dataset.regenerateQuestion))));
  }

  function renderQuestion(question, answerKey = false) {
    const teacher = state.user.role === "teacher";
    return `<div class="question-row" data-question-id="${esc(question.id)}"><div><div class="question-text"><strong>${question.number}.</strong> ${esc(question.text)}</div>
      ${question.options?.length ? `<div class="option-list">${question.options.map((option, index) => `<div>${String.fromCharCode(65 + index)}. ${esc(option)}</div>`).join("")}</div>` : ""}
      ${answerKey ? `<div style="margin-top:7px;color:#43516a;font-size:12px"><strong>Answer / key points:</strong> ${esc(question.answer || "No answer provided.")}</div>` : ""}
      </div><div style="display:flex;align-items:flex-start;gap:8px"><span class="question-marks">[${question.marks}]</span><div class="question-actions">${teacher ? `<button data-edit-question="${question.number - 1}" title="Edit">Edit</button>${answerKey ? "" : `<button data-regenerate-question="${question.number - 1}" title="Regenerate">↻</button>`}` : ""}${answerKey ? "" : `<button data-delete-question="${question.number - 1}" title="Delete">×</button>`}</div></div></div>`;
  }

  function editQuestion(index) {
    const question = state.paper.questions[index];
    if (!question) return;
    const row = app.querySelector(`[data-question-id="${CSS.escape(question.id)}"]`);
    row.querySelector(".question-text").innerHTML = `<div class="inline-edit"><textarea data-edit-text rows="3">${esc(question.text)}</textarea><textarea data-edit-answer rows="3" placeholder="Teacher answer key">${esc(question.answer)}</textarea><input type="number" min="1" data-edit-marks value="${question.marks}"><div class="inline-edit-actions"><button class="button secondary small" data-cancel-edit>Cancel</button><button class="button small" data-confirm-edit>Apply</button></div></div>`;
    row.querySelector("[data-cancel-edit]").addEventListener("click", renderPreview);
    row.querySelector("[data-confirm-edit]").addEventListener("click", () => {
      const text = row.querySelector("[data-edit-text]").value.trim();
      const answer = row.querySelector("[data-edit-answer]").value.trim();
      const marks = Number(row.querySelector("[data-edit-marks]").value);
      if (!text || !Number.isInteger(marks) || marks < 1) return showToast("Enter question text and positive whole-number marks.", true);
      state.paper.questions[index] = { ...question, text, answer, marks };
      renderPreview();
    });
  }

  function removeQuestion(index) {
    if (state.paper.questions.length <= 1) return showToast("A paper must have at least one question.", true);
    const [removed] = state.paper.questions.splice(index, 1);
    state.paper.questions.forEach((question, i) => { question.number = i + 1; });
    state.paper.questions[state.paper.questions.length - 1].marks += removed.marks;
    renderPreview();
    showToast(`Question removed. Its ${removed.marks} mark${removed.marks === 1 ? "" : "s"} were reassigned.`);
  }

  async function regenerateQuestion(index) {
    const button = app.querySelector(`[data-regenerate-question="${index}"]`);
    if (button) button.disabled = true;
    try {
      const result = await api(`/api/papers/${state.paperId}/regenerate/${encodeURIComponent(state.paper.questions[index].id)}`, { method: "POST", body: "{}" });
      state.paper.questions[index] = { ...state.paper.questions[index], ...result.question };
      renderPreview();
      showToast("Question regenerated.");
    } catch (error) {
      showToast(error.message, true);
      if (button?.isConnected) button.disabled = false;
    }
  }

  async function savePaper() {
    try {
      const result = await api(`/api/papers/${state.paperId}`, {
        method: "PUT",
        body: JSON.stringify({ questions: state.paper.questions }),
      });
      state.paper = result.paper;
      state.paper.questions.forEach((question, index) => { question.number = index + 1; });
      showToast("Paper changes saved.");
      renderPreview();
    } catch (error) { showToast(error.message, true); }
  }

  function exportPaper(target) {
    const [kind, format] = target.split("/");
    fetch(`/api/papers/${state.paperId}/export/${kind}/${format}`, { credentials: "same-origin" })
      .then(async (response) => {
        if (!response.ok) {
          const error = await response.json().catch(() => ({}));
          throw new Error(error.error || "Could not export this file.");
        }
        const blob = await response.blob();
        const link = document.createElement("a");
        link.href = URL.createObjectURL(blob);
        link.download = response.headers.get("content-disposition")?.match(/filename="?([^";]+)"?/i)?.[1] || `question-paper.${format}`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      })
      .catch((error) => showToast(error.message, true));
  }

  async function saveAllToBank() {
    const questions = state.paper.questions;
    let saved = 0;
    for (const question of questions) {
      try {
        await api("/api/questions", {
          method: "POST",
          body: JSON.stringify({
            subject: state.paper.subject, unit: state.paper.syllabus.split(/[\n,;]+/)[0] || "",
            question: question.text, answer: question.answer, type: question.type,
            marks: question.marks, difficulty: state.paper.difficulty,
          }),
        });
        saved += 1;
      } catch (error) {
        showToast(`Saved ${saved} question${saved === 1 ? "" : "s"}; ${error.message}`, true);
        return;
      }
    }
    showToast(`${saved} questions saved to your bank.`);
  }

  async function renderBank() {
    try {
      const params = new URLSearchParams(Object.fromEntries(Object.entries(state.bankFilters).filter(([, value]) => value)));
      const data = await api(`/api/questions?${params}`);
      state.bank = data.questions;
      const cards = data.questions.length ? data.questions.map((question) => `<article class="bank-card"><div><div class="check-grid"><span class="badge">${esc(question.subject)}</span><span class="badge">${esc(question.type)}</span><span class="badge">${esc(question.difficulty)}</span><span class="badge">${question.marks} marks</span></div><h4>${esc(question.question)}</h4><p>${question.unit ? `${esc(question.unit)} · ` : ""}${question.answer ? `Answer: ${esc(question.answer)}` : "No answer key added."}</p></div><div class="bank-actions"><button class="button secondary small" data-edit-bank="${question.id}">Edit</button><button class="button danger small" data-delete-bank="${question.id}">Delete</button></div></article>`).join("")
        : `<div class="empty-state"><strong>No matching questions</strong>Add a question or change your filters.</div>`;
      shell(`<div class="page-heading"><div><div class="eyebrow">Reusable content</div><h1>Question bank</h1><p>Search, organize, and manage questions for your next paper.</p></div><button class="button" data-add-question>＋ Add question</button></div>
        <section class="panel" style="margin-bottom:15px"><div class="toolbar" style="margin:0">
          <input class="toolbar-input" id="bank-search" placeholder="Search questions…" value="${esc(state.bankFilters.search)}">
          <input class="toolbar-input" id="bank-subject" placeholder="Filter by subject" value="${esc(state.bankFilters.subject)}">
          <input class="toolbar-input" id="bank-unit" placeholder="Filter by unit" value="${esc(state.bankFilters.unit)}">
          <input class="toolbar-input" id="bank-marks" type="number" min="1" placeholder="Marks" value="${esc(state.bankFilters.marks)}">
          <select class="toolbar-input" id="bank-difficulty" style="width:145px"><option value="">All difficulties</option>${["Easy", "Medium", "Hard"].map((item) => `<option ${state.bankFilters.difficulty === item ? "selected" : ""}>${item}</option>`).join("")}</select>
          <button class="button secondary small" data-filter>Filter</button><button class="button secondary small" data-clear-filter>Clear</button>
        </div></section><div class="data-grid">${cards}</div>`, "Question bank");
      app.querySelector("[data-add-question]").addEventListener("click", () => openQuestionModal());
      app.querySelector("[data-filter]").addEventListener("click", collectFilters);
      app.querySelector("[data-clear-filter]").addEventListener("click", () => { state.bankFilters = { search: "", subject: "", unit: "", marks: "", difficulty: "" }; renderBank(); });
      app.querySelectorAll("[data-edit-bank]").forEach((button) => button.addEventListener("click", () => {
        const question = state.bank.find((item) => item.id === Number(button.dataset.editBank));
        if (question) openQuestionModal(question);
      }));
      app.querySelectorAll("[data-delete-bank]").forEach((button) => button.addEventListener("click", () => deleteBankQuestion(Number(button.dataset.deleteBank))));
    } catch (error) { showToast(error.message, true); }
  }

  function collectFilters() {
    for (const key of Object.keys(state.bankFilters)) {
      const input = app.querySelector(`#bank-${key}`);
      state.bankFilters[key] = input?.value.trim() || "";
    }
    renderBank();
  }

  function openQuestionModal(question = null) {
    state.editingQuestion = question;
    const isEdit = Boolean(question);
    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop";
    backdrop.innerHTML = `<section class="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title"><div class="modal-head"><h3 id="modal-title">${isEdit ? "Edit question" : "Add question"}</h3><button class="close-button" data-close aria-label="Close">×</button></div>
      <form id="bank-form" class="data-grid">
        <div class="field"><label for="bank-question">Question</label><textarea id="bank-question" name="question" maxlength="2000" required>${esc(question?.question || "")}</textarea></div>
        <div class="field-grid"><div class="field"><label for="bank-subject-edit">Subject</label><input id="bank-subject-edit" name="subject" required maxlength="120" value="${esc(question?.subject || state.paper?.subject || "")}"></div>
          <div class="field"><label for="bank-unit-edit">Unit / topic</label><input id="bank-unit-edit" name="unit" maxlength="120" value="${esc(question?.unit || "")}"></div>
          <div class="field"><label for="bank-type">Question type</label><select id="bank-type" name="type">${questionTypes.map((type) => `<option ${question?.type === type ? "selected" : ""}>${type}</option>`).join("")}</select></div>
          <div class="field"><label for="bank-difficulty-edit">Difficulty</label><select id="bank-difficulty-edit" name="difficulty">${["Easy", "Medium", "Hard"].map((item) => `<option ${question?.difficulty === item ? "selected" : ""}>${item}</option>`).join("")}</select></div>
          <div class="field"><label for="bank-marks-edit">Marks</label><input id="bank-marks-edit" name="marks" type="number" min="1" max="100" required value="${esc(question?.marks || 1)}"></div>
        </div><div class="field"><label for="bank-answer">Answer / key points</label><textarea id="bank-answer" name="answer" maxlength="4000">${esc(question?.answer || "")}</textarea></div>
        <div class="modal-actions"><button type="button" class="button secondary" data-close>Cancel</button><button class="button" type="submit">${isEdit ? "Save changes" : "Add to bank"}</button></div>
      </form></section>`;
    document.body.appendChild(backdrop);
    backdrop.querySelectorAll("[data-close]").forEach((button) => button.addEventListener("click", () => backdrop.remove()));
    backdrop.addEventListener("click", (event) => { if (event.target === backdrop) backdrop.remove(); });
    backdrop.querySelector("#bank-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const values = Object.fromEntries(new FormData(event.currentTarget));
      values.marks = Number(values.marks);
      const save = event.currentTarget.querySelector('button[type="submit"]');
      save.disabled = true;
      try {
        await api(isEdit ? `/api/questions/${question.id}` : "/api/questions", {
          method: isEdit ? "PUT" : "POST", body: JSON.stringify(values),
        });
        backdrop.remove();
        showToast(isEdit ? "Question updated." : "Question added.");
        renderBank();
      } catch (error) {
        showToast(error.message, true);
        save.disabled = false;
      }
    });
    backdrop.querySelector("#bank-question").focus();
  }

  async function deleteBankQuestion(id) {
    if (!window.confirm("Delete this question from your bank?")) return;
    try {
      await api(`/api/questions/${id}`, { method: "DELETE", body: "{}" });
      showToast("Question deleted.");
      renderBank();
    } catch (error) { showToast(error.message, true); }
  }

  function openProfile() {
    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop";
    backdrop.innerHTML = `<section class="modal" role="dialog" aria-modal="true"><div class="modal-head"><h3>My profile</h3><button class="close-button" data-close aria-label="Close">×</button></div>
      <div class="profile-mini" style="padding:0;border:0"><span class="avatar" style="width:48px;height:48px">${esc(initials(state.user.name))}</span><div><strong>${esc(state.user.name)}</strong><small>${esc(state.user.role)}</small></div></div>
      <div class="data-grid" style="margin-top:20px"><div><div class="field-help">EMAIL ADDRESS</div><strong>${esc(state.user.email)}</strong></div><div><div class="field-help">ACCOUNT ROLE</div><strong style="text-transform:capitalize">${esc(state.user.role)}</strong></div></div>
      <div class="modal-actions"><button class="button" data-close>Done</button></div></section>`;
    document.body.appendChild(backdrop);
    backdrop.querySelectorAll("[data-close]").forEach((button) => button.addEventListener("click", () => backdrop.remove()));
    backdrop.addEventListener("click", (event) => { if (event.target === backdrop) backdrop.remove(); });
  }

  async function init() {
    try {
      const csrf = await fetch("/api/auth/csrf", { credentials: "same-origin" }).then((response) => response.json());
      state.csrf = csrf.token;
      const result = await api("/api/auth/me");
      if (!result.user) return renderAuth("login");
      state.user = result.user;
      state.csrf = result.csrf;
      await navigate("dashboard");
    } catch {
      renderAuth("login");
    }
  }

  init();
})();
