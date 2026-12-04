import streamlit as st

from app import QUESTION_TYPES, build_questions, make_export, validate_paper


st.set_page_config(page_title="PaperPilot", page_icon="📝", layout="wide")
st.title("PaperPilot")
st.caption("Generate and download a question paper from your syllabus.")

with st.form("paper_form"):
    institution = st.text_input("Institution name", "Example University")
    exam_name = st.text_input("Examination name", "Final Examination")
    course = st.text_input("Course / branch", "Computer Science")
    semester = st.text_input("Semester / year", "Semester 1")
    subject = st.text_input("Subject name", "Computer Science")
    subject_code = st.text_input("Subject code", "CS101")
    syllabus = st.text_area(
        "Syllabus / topics",
        "Data structures\nAlgorithms\nComputer networks",
        height=140,
    )

    left, middle, right = st.columns(3)
    with left:
        question_count = st.number_input(
            "Number of questions", min_value=1, max_value=100, value=5, step=1
        )
    with middle:
        total_marks = st.number_input(
            "Total marks", min_value=int(question_count), max_value=1000,
            value=max(25, int(question_count)), step=1,
        )
    with right:
        duration = st.number_input(
            "Duration (minutes)", min_value=1, max_value=600, value=90, step=1
        )

    left, right = st.columns(2)
    with left:
        difficulty = st.selectbox("Difficulty", ["Easy", "Medium", "Hard"], index=1)
        question_types = st.multiselect(
            "Question types",
            sorted(QUESTION_TYPES),
            default=["MCQ", "Short Answer"],
        )
    with right:
        sections = st.number_input(
            "Sections",
            min_value=1,
            max_value=min(3, int(question_count)),
            value=min(2, int(question_count)),
            step=1,
        )
        pattern = st.text_input("Question paper pattern", "Answer all questions")

    submitted = st.form_submit_button("Generate question paper", type="primary")

if submitted:
    st.session_state.pop("generated_paper", None)
    form_data = {
        "institution": institution,
        "exam_name": exam_name,
        "course": course,
        "semester": semester,
        "subject": subject,
        "subject_code": subject_code,
        "syllabus": syllabus,
        "number_of_questions": question_count,
        "total_marks": total_marks,
        "duration": duration,
        "difficulty": difficulty,
        "question_types": question_types,
        "sections": sections,
        "pattern": pattern,
    }
    try:
        paper = validate_paper(form_data)
        paper["questions"] = build_questions(
            paper, paper["total_marks"], paper["question_types"]
        )
        if sum(question["marks"] for question in paper["questions"]) != paper["total_marks"]:
            raise RuntimeError("Generated marks did not match the requested total.")
        paper["instructions"] = [
            "Answer all questions.",
            "Figures in the right margin indicate marks.",
            "Write answers clearly and show your working where applicable.",
        ]
        st.session_state["generated_paper"] = paper
    except (ValueError, RuntimeError) as exc:
        st.error(str(exc))

paper = st.session_state.get("generated_paper")
if paper:
    st.success("Question paper generated.")
    st.subheader(f"{paper['exam_name']} — {paper['subject']}")
    st.write(
        f"**{paper['institution']}**  \n"
        f"{paper['course']} · {paper['semester']} · "
        f"{paper['duration']} minutes · {paper['total_marks']} marks"
    )
    for instruction in paper["instructions"]:
        st.markdown(f"- {instruction}")

    for question in paper["questions"]:
        with st.container(border=True):
            st.markdown(
                f"**{question['section']} · Question {question['number']}** "
                f"({question['marks']} marks · {question['type']})"
            )
            st.write(question["text"])
            for index, option in enumerate(question.get("options", [])):
                st.write(f"{chr(65 + index)}. {option}")

    st.subheader("Downloads")
    columns = st.columns(4)
    for column, kind, file_format, label in [
        (columns[0], "paper", "pdf", "Question paper (PDF)"),
        (columns[1], "paper", "docx", "Question paper (Word)"),
        (columns[2], "key", "pdf", "Answer key (PDF)"),
        (columns[3], "key", "docx", "Answer key (Word)"),
    ]:
        output, mimetype, extension, title = make_export(paper, kind, file_format)
        column.download_button(
            label,
            data=output.getvalue(),
            file_name=f"{title}{extension}",
            mime=mimetype,
            key=f"download_{kind}_{file_format}",
            use_container_width=True,
        )
