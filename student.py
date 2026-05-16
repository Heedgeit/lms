import streamlit as st
from datetime import datetime
from db import (
    get_all_assignments,
    get_assignment_by_id,
    create_submission,
    get_student_submissions,
    count_student_submissions,
    student_has_reviewed_submission,
    validate_submission,
)
from file_utils import extract_text
from ai_grading import grade_submission


# ═════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═════════════════════════════════════════════════════════════════════════════

def _deadline_status(assignment: dict) -> tuple[str, bool]:
    """
    Returns (label, is_closed).
    is_closed is True when the deadline has passed.
    """
    dl = assignment.get("deadline")
    if not dl:
        return "No deadline", False
    try:
        dt = datetime.fromisoformat(dl)
        label = dt.strftime("%d %b %Y, %H:%M UTC")
        if datetime.utcnow() > dt:
            return f"{label} ⛔ Closed", True
        return label, False
    except ValueError:
        return dl, False


def _submission_status_banner(assignment: dict, student_email: str):
    """
    Show a coloured banner with the student's submission status and any
    constraints on the selected assignment. Returns True if the student
    is still allowed to submit, False if they are locked out.
    """
    max_allowed = int(assignment.get("max_submissions") or 1)
    used        = count_student_submissions(assignment["id"], student_email)
    reviewed    = student_has_reviewed_submission(assignment["id"], student_email)
    dl_label, dl_closed = _deadline_status(assignment)
    strategy    = assignment.get("scoring_strategy", "latest")

    # Build info line
    strategy_label = (
        "🏆 Best submission counts" if strategy == "best"
        else "🕐 Latest submission counts"
    )
    min_w = assignment.get("min_words")
    max_w = assignment.get("max_words")
    word_limit = (
        f"Word limits: {min_w or '—'} min / {max_w or '—'} max"
        if (min_w or max_w) else ""
    )

    info_parts = [
        f"Attempts: **{used}/{max_allowed}**",
        strategy_label,
        f"Deadline: **{dl_label}**",
    ]
    if word_limit:
        info_parts.append(word_limit)

    st.info("  \n".join(info_parts))

    # Hard locks
    if reviewed:
        st.error(
            "🔒 Your submission has been reviewed by a tutor. "
            "No further submissions are allowed for this assignment."
        )
        return False

    if dl_closed:
        st.error("⛔ The deadline for this assignment has passed.")
        return False

    if used >= max_allowed:
        st.warning(
            f"You have used all **{max_allowed}** allowed attempt(s). "
            "No more submissions are accepted."
        )
        return False

    remaining = max_allowed - used
    if remaining < max_allowed:
        st.warning(
            f"You have **{remaining}** attempt(s) remaining. "
            "Submit carefully — once reviewed you cannot resubmit."
        )

    return True


# ═════════════════════════════════════════════════════════════════════════════
# MAIN DASHBOARD
# ═════════════════════════════════════════════════════════════════════════════

def student_dashboard(show_history=False):
    st.header("Student Dashboard")

    # ── SUBMIT ASSIGNMENT ────────────────────────────────────────────────────
    if not show_history:
        assignments = get_all_assignments()

        if not assignments:
            st.info("No assignments available yet.")
            return

        selected = st.selectbox(
            "Select Assignment", assignments,
            format_func=lambda x: x["title"]
        )

        student_email = st.session_state.user["email"]

        # Assignment description
        if selected.get("description"):
            st.write(selected["description"])

        # Rubric preview
        with st.expander("📋 View rubric"):
            rubric      = selected["rubric"]
            total_marks = sum(c.get("marks", 0) for c in rubric if isinstance(c, dict))
            for crit in rubric:
                if isinstance(crit, dict):
                    st.markdown(
                        f"- **{crit.get('criterion', 'Criterion')}** "
                        f"— {crit.get('marks', '?')} marks  \n"
                        f"  _{crit.get('description', '')}_"
                    )
            st.markdown(f"**Total available: {total_marks} marks**")

        # Status banner — also gates submission
        can_submit = _submission_status_banner(selected, student_email)

        if not can_submit:
            return

        # File upload + submission
        uploaded_file = st.file_uploader(
            "Upload your submission (PDF, DOCX, or TXT)",
            type=["pdf", "docx", "txt"]
        )

        if uploaded_file:
            text       = extract_text(uploaded_file)
            word_count = len(text.split()) if text else 0
            st.caption(f"Extracted **{word_count}** words from **{uploaded_file.name}**")

            # Pre-validate before grading so we don't waste an API call
            pre_errors = validate_submission(selected, student_email, word_count)

            if pre_errors:
                for err in pre_errors:
                    st.error(f"❌ {err}")
            else:
                if st.button("Submit Assignment", type="primary"):
                    with st.spinner("Grading your submission…"):
                        result = grade_submission(text, selected["rubric"])

                    # Final guard (race-condition safe): re-validate after grade
                    post_errors = validate_submission(selected, student_email, word_count)
                    if post_errors:
                        for err in post_errors:
                            st.error(f"❌ {err}")
                        return

                    create_submission(
                        assignment_id = selected["id"],
                        student_email = student_email,
                        content       = text,
                        result        = result,
                        file_name     = uploaded_file.name,
                    )

                    if "error" in result:
                        st.warning("Grading encountered an error — submission saved.")
                        st.json(result)
                    else:
                        st.success("✅ Submitted and graded successfully!")
                        _render_result_card(result, selected["rubric"])

    # ── SUBMISSION HISTORY ───────────────────────────────────────────────────
    else:
        st.subheader("Submission History")
        history = get_student_submissions(st.session_state.user["email"])

        if not history:
            st.info("No submissions yet.")
            return

        # Group by assignment so we can show the effective (best/latest) one
        by_assignment: dict[int, list] = {}
        for item in history:
            by_assignment.setdefault(item["assignment_id"], []).append(item)

        for asgn_id, items in by_assignment.items():
            asgn = get_assignment_by_id(asgn_id)
            strategy = (asgn["scoring_strategy"] if asgn else "latest") or "latest"

            # Determine which submission is the "effective" one
            if strategy == "best":
                def _score(i):
                    s = i["override_score"] if i["override_score"] is not None \
                        else i["total_score"]
                    return s or 0
                effective_item = max(items, key=_score)
                strategy_label = "🏆 Best"
            else:
                effective_item = items[0]  # already sorted newest-first
                strategy_label = "🕐 Latest"

            st.markdown(f"### 📘 {items[0]['assignment']}")
            st.caption(
                f"{len(items)} submission(s) — "
                f"**{strategy_label} submission counts**"
            )

            # Show all attempts, badge the effective one
            for idx, item in enumerate(items):
                is_effective = item["id"] == effective_item["id"]
                effective    = (
                    item["override_score"] if item["override_score"] is not None
                    else item["total_score"]
                )
                max_s        = item["max_score"]
                score_label  = (
                    f"{effective}/{max_s}" if max_s else str(effective)
                ) if effective is not None else "Unscored"

                reviewed_tag = (
                    f"  ✅ Reviewed by {item['reviewed_by']}"
                    if item["reviewed_by"] else ""
                )
                badge = " ⭐ **Counts**" if is_effective else ""

                with st.expander(
                    f"Attempt {len(items) - idx}  —  {score_label}  "
                    f"|  {item['date'][:10]}{reviewed_tag}{badge}"
                ):
                    col1, col2, col3 = st.columns(3)
                    col1.metric("AI Score",   item["total_score"])
                    col2.metric("Max Score",  item["max_score"] or "—")
                    col3.metric(
                        "Final Score",
                        item["override_score"]
                        if item["override_score"] is not None
                        else item["total_score"]
                    )

                    overrides = item.get("criteria_overrides", {})
                    if item["criteria_scores"]:
                        st.markdown("**Criterion Breakdown**")
                        for crit in item["criteria_scores"]:
                            name     = crit.get("criterion", "Criterion")
                            awarded  = crit.get("awarded", 0)
                            max_c    = crit.get("max")
                            just     = crit.get("justification", "")
                            override = overrides.get(name)

                            ai_str  = f"{awarded}/{max_c}" if max_c is not None else str(awarded)
                            ov_line = (
                                f" → **Tutor adjusted to {override}/{max_c}** ✅"
                                if override is not None else ""
                            )
                            st.markdown(
                                f"- **{name}**: {ai_str}{ov_line}  \n  _{just}_"
                            )

                    if item["ai_feedback"]:
                        st.markdown("**AI Feedback**")
                        st.info(item["ai_feedback"])

                    if item["override_feedback"]:
                        st.markdown("**Tutor Note**")
                        st.success(item["override_feedback"])

            st.markdown("---")


# ═════════════════════════════════════════════════════════════════════════════
# INLINE RESULT CARD — shown immediately after successful submission
# ═════════════════════════════════════════════════════════════════════════════

def _render_result_card(result: dict, rubric: list):
    total    = result.get("total_score")
    max_s    = result.get("max_score") or sum(
        c.get("marks", 0) for c in rubric if isinstance(c, dict)
    )
    feedback = result.get("feedback", "")

    st.markdown("---")
    st.markdown("### 🤖 AI Grading Result")

    col1, col2 = st.columns(2)
    col1.metric("Your Score", total)
    col2.metric("Out of",     max_s or "—")

    if feedback:
        st.info(feedback)

    breakdown = result.get("breakdown", [])
    if breakdown:
        st.markdown("**Criterion Breakdown**")
        for entry in breakdown:
            if not isinstance(entry, dict):
                continue
            name     = entry.get("criterion", "Criterion")
            awarded  = entry.get("awarded_marks", 0)
            max_c    = entry.get("max_marks")
            mark_str = f"{awarded}/{max_c}" if max_c is not None else str(awarded)
            note     = entry.get("justification", "")
            st.markdown(f"- **{name}**: {mark_str}  \n  _{note}_")
