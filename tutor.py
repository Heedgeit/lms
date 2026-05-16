import streamlit as st
import json
from datetime import datetime, date
from db import (
    create_assignment,
    update_assignment,
    get_all_assignments,
    get_assignments_by_tutor,
    get_submissions_by_assignment,
    get_all_results_by_assignment,
    get_submission_content,
    update_submission_review,
    get_all_users,
    delete_user,
    delete_assignment,
    reset_database,
)


# ═════════════════════════════════════════════════════════════════════════════
# SHARED: Assignment settings form
# Renders title, description, rubric builder + submission policy fields.
# Returns (title, description, rubric, max_submissions, scoring_strategy,
#          min_words, max_words, deadline_str) — or None values if invalid.
# ═════════════════════════════════════════════════════════════════════════════

def _assignment_settings_form(
    key_prefix: str,
    defaults: dict | None = None,
) -> dict:
    """
    Render a complete assignment settings block.

    key_prefix  — unique string so widgets don't clash between create/edit modes.
    defaults    — dict with existing field values when editing; None for create.

    Returns a dict with keys:
        title, description, rubric,
        max_submissions, scoring_strategy, min_words, max_words, deadline
    """
    d = defaults or {}

    title = st.text_input(
        "Assignment Title",
        value=d.get("title", ""),
        key=f"{key_prefix}_title",
    )
    description = st.text_area(
        "Description",
        value=d.get("description", ""),
        key=f"{key_prefix}_desc",
    )

    st.markdown("---")
    st.markdown("#### 📋 Rubric")

    # ── Rubric Builder ──────────────────────────────────────────────────────
    rubric_key = f"{key_prefix}_rubric_criteria"
    if rubric_key not in st.session_state:
        # Pre-populate from existing rubric when editing
        st.session_state[rubric_key] = list(d.get("rubric", []))

    with st.container(border=True):
        st.markdown("**Add a criterion**")
        col1, col2 = st.columns([3, 1])
        new_name = col1.text_input(
            "Criterion name",
            placeholder="e.g. Clarity of argument",
            key=f"{key_prefix}_new_crit_name",
        )
        new_marks = col2.number_input(
            "Max marks", min_value=1, max_value=100,
            value=10, key=f"{key_prefix}_new_crit_marks",
        )
        new_desc = st.text_input(
            "What does full marks look like?",
            placeholder="e.g. Ideas presented with no ambiguity",
            key=f"{key_prefix}_new_crit_desc",
        )
        if st.button("➕ Add Criterion", key=f"{key_prefix}_add_crit",
                     use_container_width=True):
            if not new_name.strip():
                st.warning("Please enter a criterion name.")
            else:
                st.session_state[rubric_key].append({
                    "criterion":   new_name.strip(),
                    "marks":       int(new_marks),
                    "description": new_desc.strip(),
                })
                st.rerun()

    criteria = st.session_state[rubric_key]

    if criteria:
        st.markdown("**Current criteria**")
        total = sum(c["marks"] for c in criteria)
        st.info(f"Total marks: **{total}**")
        to_delete = None
        to_edit   = None

        for i, crit in enumerate(criteria):
            with st.container(border=True):
                # Check if this row is in edit mode
                edit_key = f"{key_prefix}_editing_{i}"
                if st.session_state.get(edit_key):
                    # ── EDIT MODE ───────────────────────────────────────
                    st.markdown(f"**Editing criterion {i + 1}**")
                    ec1, ec2 = st.columns([3, 1])
                    edited_name  = ec1.text_input(
                        "Name", value=crit["criterion"],
                        key=f"{key_prefix}_edit_name_{i}",
                    )
                    edited_marks = ec2.number_input(
                        "Marks", min_value=1, max_value=100,
                        value=crit["marks"], key=f"{key_prefix}_edit_marks_{i}",
                    )
                    edited_desc = st.text_input(
                        "Description", value=crit.get("description", ""),
                        key=f"{key_prefix}_edit_desc_{i}",
                    )
                    s1, s2 = st.columns(2)
                    if s1.button("💾 Save", key=f"{key_prefix}_save_{i}"):
                        st.session_state[rubric_key][i] = {
                            "criterion":   edited_name.strip(),
                            "marks":       int(edited_marks),
                            "description": edited_desc.strip(),
                        }
                        st.session_state[edit_key] = False
                        st.rerun()
                    if s2.button("✖ Cancel", key=f"{key_prefix}_cancel_{i}"):
                        st.session_state[edit_key] = False
                        st.rerun()
                else:
                    # ── VIEW MODE ───────────────────────────────────────
                    cols = st.columns([4, 1, 1, 1])
                    cols[0].markdown(
                        f"**{crit['criterion']}**  \n"
                        f"_{crit.get('description') or 'No description'}_"
                    )
                    cols[1].markdown(f"**{crit['marks']} marks**")
                    if cols[2].button("✏️", key=f"{key_prefix}_edit_{i}",
                                      help="Edit criterion"):
                        st.session_state[edit_key] = True
                        st.rerun()
                    if cols[3].button("🗑️", key=f"{key_prefix}_del_{i}",
                                      help="Remove criterion"):
                        to_delete = i

        if to_delete is not None:
            st.session_state[rubric_key].pop(to_delete)
            st.rerun()
    else:
        st.caption("No criteria yet — add your first one above.")

    # ── Submission policy ───────────────────────────────────────────────────
    st.markdown("---")
    st.markdown("#### ⚙️ Submission Policy")

    pc1, pc2 = st.columns(2)
    max_submissions = pc1.number_input(
        "Max submissions per student",
        min_value=1, max_value=20,
        value=int(d.get("max_submissions") or 1),
        key=f"{key_prefix}_max_subs",
        help="How many attempts each student is allowed.",
    )
    scoring_strategy = pc2.selectbox(
        "Which submission counts?",
        options=["latest", "best"],
        index=0 if d.get("scoring_strategy", "latest") == "latest" else 1,
        key=f"{key_prefix}_scoring",
        help="'latest' uses the most recent attempt; 'best' uses the highest-scoring one.",
        format_func=lambda x: "🕐 Latest submission" if x == "latest"
                              else "🏆 Best submission",
    )

    st.markdown("**Word count limits** *(optional)*")
    wc1, wc2 = st.columns(2)
    min_words = wc1.number_input(
        "Min words", min_value=0, value=int(d.get("min_words") or 0),
        key=f"{key_prefix}_min_words",
    )
    max_words = wc2.number_input(
        "Max words", min_value=0, value=int(d.get("max_words") or 0),
        key=f"{key_prefix}_max_words",
        help="Set to 0 to disable the limit.",
    )

    st.markdown("**Deadline** *(optional)*")
    use_deadline = st.checkbox(
        "Set a submission deadline",
        value=bool(d.get("deadline")),
        key=f"{key_prefix}_use_deadline",
    )
    deadline_str: str | None = None
    if use_deadline:
        existing_date = date.today()
        existing_time_h, existing_time_m = 23, 59
        if d.get("deadline"):
            try:
                dt = datetime.fromisoformat(d["deadline"])
                existing_date   = dt.date()
                existing_time_h = dt.hour
                existing_time_m = dt.minute
            except ValueError:
                pass

        dl1, dl2, dl3 = st.columns([2, 1, 1])
        dl_date = dl1.date_input(
            "Date", value=existing_date, key=f"{key_prefix}_dl_date",
        )
        dl_hour = dl2.number_input(
            "Hour (UTC)", min_value=0, max_value=23,
            value=existing_time_h, key=f"{key_prefix}_dl_hour",
        )
        dl_min = dl3.number_input(
            "Minute", min_value=0, max_value=59,
            value=existing_time_m, key=f"{key_prefix}_dl_min",
        )
        deadline_str = datetime(
            dl_date.year, dl_date.month, dl_date.day,
            int(dl_hour), int(dl_min)
        ).isoformat()

    return {
        "title":            title,
        "description":      description,
        "rubric":           criteria,
        "max_submissions":  int(max_submissions),
        "scoring_strategy": scoring_strategy,
        "min_words":        int(min_words) if min_words else None,
        "max_words":        int(max_words) if max_words else None,
        "deadline":         deadline_str,
    }


def clear_rubric_builder(key_prefix: str):
    st.session_state.pop(f"{key_prefix}_rubric_criteria", None)


# ═════════════════════════════════════════════════════════════════════════════
# MANAGEMENT PANEL
# ═════════════════════════════════════════════════════════════════════════════

def _management_panel():
    st.subheader("⚙️ Management")

    with st.expander("👤 Remove a user"):
        users = get_all_users()
        current_email = st.session_state.user["email"]
        removable = [u for u in users if u["email"] != current_email]
        if not removable:
            st.info("No other users to remove.")
        else:
            labels = {f"{u['name']} <{u['email']}> [{u['role']}]": u["email"]
                      for u in removable}
            chosen = st.selectbox("Select user", list(labels.keys()),
                                   key="remove_user_select")
            if st.checkbox(f"Permanently delete **{chosen}**", key="confirm_user_del"):
                if st.button("🗑️ Remove User", key="btn_remove_user"):
                    delete_user(labels[chosen])
                    st.success("User removed.")
                    st.rerun()

    with st.expander("📝 Remove an assignment"):
        assignments = get_all_assignments()
        if not assignments:
            st.info("No assignments yet.")
        else:
            asgn_labels = {f"[{a['id']}] {a['title']}": a["id"] for a in assignments}
            chosen_asgn = st.selectbox("Select assignment", list(asgn_labels.keys()),
                                        key="remove_asgn_select")
            if st.checkbox("Delete assignment and ALL its submissions",
                            key="confirm_asgn_del"):
                if st.button("🗑️ Remove Assignment", key="btn_remove_asgn"):
                    delete_assignment(asgn_labels[chosen_asgn])
                    st.success("Assignment removed.")
                    st.rerun()

    with st.expander("⚠️ Reset entire database"):
        st.error("**Danger zone.** Deletes ALL data including your own account.")
        confirm_r  = st.checkbox("I understand this is irreversible", key="confirm_reset")
        reset_word = st.text_input("Type RESET to confirm", key="reset_phrase")
        if st.button("💣 Reset Database",
                      disabled=not (confirm_r and reset_word == "RESET"),
                      key="btn_reset_db"):
            reset_database()
            st.session_state.user = None
            st.rerun()


# ═════════════════════════════════════════════════════════════════════════════
# SUBMISSION DETAIL — criterion display + override form
# ═════════════════════════════════════════════════════════════════════════════

def _submission_detail(sub: dict):
    effective = (
        sub["override_score"] if sub["override_score"] is not None
        else sub["total_score"]
    )
    max_s = sub["max_score"]

    c1, c2, c3 = st.columns(3)
    c1.metric("AI Score",    f"{sub['total_score']}/{max_s or '—'}")
    c2.metric("Final Score", f"{effective}/{max_s or '—'}")
    c3.metric("Reviewed by", sub["reviewed_by"] or "Not yet")

    if sub["ai_feedback"]:
        st.info(f"**AI Feedback:** {sub['ai_feedback']}")

    st.markdown("##### Criterion Breakdown")
    overrides = sub.get("criteria_overrides", {})

    if sub["criteria_scores"]:
        for crit in sub["criteria_scores"]:
            name     = crit.get("criterion", "Criterion")
            awarded  = crit.get("awarded", 0)
            max_c    = crit.get("max")
            just     = crit.get("justification", "")
            override = overrides.get(name)

            ai_str  = f"{awarded}/{max_c}" if max_c is not None else str(awarded)
            ov_str  = (f"{override}/{max_c}" if max_c is not None else str(override)) \
                      if override is not None else None

            with st.container(border=True):
                cols = st.columns([3, 1, 1])
                cols[0].markdown(f"**{name}**  \n_{just}_")
                cols[1].markdown(f"AI: **{ai_str}**")
                cols[2].markdown(f"Override: **{ov_str}** ✅" if ov_str else "—")
    else:
        st.caption("No criterion breakdown available.")

    if st.button("📄 View Full Submission Text", key=f"view_content_{sub['id']}"):
        content = get_submission_content(sub["id"])
        if content:
            st.caption(
                f"File: **{content['file_name'] or 'unknown'}**  "
                f"| Words: **{content['word_count'] or '—'}**"
            )
            st.text_area("", value=content["raw_text"], height=280,
                         key=f"txt_{sub['id']}", disabled=True)
        else:
            st.warning("Submission text not found.")

    st.markdown("---")
    st.markdown("##### ✏️ Tutor Override")
    st.caption(
        "Adjust individual criterion scores. "
        "The total is auto-calculated but you can change it if needed."
    )

    with st.form(key=f"override_form_{sub['id']}"):
        crit_overrides = dict(overrides)

        if sub["criteria_scores"]:
            st.markdown("**Per-criterion overrides**")
            cols_header = st.columns([3, 1, 1])
            cols_header[0].markdown("**Criterion**")
            cols_header[1].markdown("**AI score**")
            cols_header[2].markdown("**Your score**")

            for crit in sub["criteria_scores"]:
                name    = crit.get("criterion", "")
                max_c   = float(crit.get("max") or 100)
                ai_val  = float(crit.get("awarded", 0))
                current = float(crit_overrides.get(name, ai_val))

                row = st.columns([3, 1, 1])
                row[0].markdown(f"**{name}**")
                row[1].markdown(f"{ai_val}/{max_c}")
                new_val = row[2].number_input(
                    f"override_{name}",
                    label_visibility="collapsed",
                    min_value=0.0, max_value=max_c,
                    value=current, step=0.5,
                    key=f"crit_{sub['id']}_{name}",
                )
                crit_overrides[name] = new_val

        st.markdown("---")

        auto_total = round(sum(crit_overrides.values()), 1) if crit_overrides else (
            sub["override_score"] or sub["total_score"] or 0
        )
        new_total = st.number_input(
            "Total score override",
            min_value=0.0,
            max_value=float(sub["max_score"] or 100),
            value=float(sub["override_score"]) if sub["override_score"] is not None
                  else float(auto_total),
            step=0.5,
            help="Auto-filled from criterion overrides — adjust if needed.",
        )

        new_feedback = st.text_area(
            "Feedback note to student",
            value=sub["override_feedback"] or "",
            placeholder="Explain your adjustments here...",
        )

        if st.form_submit_button("💾 Save Override", type="primary"):
            update_submission_review(
                submission_id      = sub["id"],
                override_score     = new_total,
                override_feedback  = new_feedback,
                reviewed_by        = st.session_state.user["name"],
                criteria_overrides = crit_overrides,
            )
            st.success("Override saved.")
            st.rerun()


# ═════════════════════════════════════════════════════════════════════════════
# MAIN DASHBOARD
# ═════════════════════════════════════════════════════════════════════════════

def tutor_dashboard(view_mode="create"):
    st.header("Tutor Dashboard")

    # ── CREATE ───────────────────────────────────────────────────────────────
    if view_mode == "create":
        st.subheader("Create Assignment")
        fields = _assignment_settings_form(key_prefix="create")

        st.markdown("---")
        if st.button("✅ Create Assignment", type="primary"):
            if not fields["title"].strip():
                st.warning("Assignment title is required.")
            elif not fields["rubric"]:
                st.warning("Please add at least one criterion.")
            else:
                create_assignment(
                    title            = fields["title"].strip(),
                    description      = fields["description"],
                    rubric           = fields["rubric"],
                    tutor_email      = st.session_state.user["email"],
                    max_submissions  = fields["max_submissions"],
                    scoring_strategy = fields["scoring_strategy"],
                    min_words        = fields["min_words"],
                    max_words        = fields["max_words"],
                    deadline         = fields["deadline"],
                )
                clear_rubric_builder("create")
                st.success("Assignment created!")
                st.rerun()

    # ── EDIT ─────────────────────────────────────────────────────────────────
    elif view_mode == "edit":
        st.subheader("Edit Assignment")

        assignments = get_assignments_by_tutor(st.session_state.user["email"])
        if not assignments:
            st.info("You have no assignments to edit.")
            return

        selected = st.selectbox(
            "Choose assignment to edit",
            assignments,
            format_func=lambda a: a["title"],
            key="edit_asgn_select",
        )

        # One edit form per assignment — re-seed rubric builder when selection changes
        seed_key = f"edit_seed_{selected['id']}"
        if seed_key not in st.session_state:
            # Reset rubric builder state to match the selected assignment
            st.session_state["edit_rubric_criteria"] = list(selected["rubric"])
            st.session_state[seed_key] = True
            # Clear old seed keys for other assignments
            for k in list(st.session_state.keys()):
                if k.startswith("edit_seed_") and k != seed_key:
                    del st.session_state[k]

        st.markdown("---")
        fields = _assignment_settings_form(
            key_prefix="edit",
            defaults=selected,
        )

        st.markdown("---")
        if st.button("💾 Save Changes", type="primary", key="save_edit_btn"):
            if not fields["title"].strip():
                st.warning("Assignment title is required.")
            elif not fields["rubric"]:
                st.warning("Please add at least one criterion.")
            else:
                update_assignment(
                    assignment_id    = selected["id"],
                    title            = fields["title"].strip(),
                    description      = fields["description"],
                    rubric           = fields["rubric"],
                    max_submissions  = fields["max_submissions"],
                    scoring_strategy = fields["scoring_strategy"],
                    min_words        = fields["min_words"],
                    max_words        = fields["max_words"],
                    deadline         = fields["deadline"],
                )
                # Clear seed so next load re-populates correctly
                st.session_state.pop(seed_key, None)
                st.success(f"'{fields['title']}' updated successfully.")
                st.rerun()

    # ── VIEW SUBMISSIONS ─────────────────────────────────────────────────────
    elif view_mode == "view":
        st.subheader("Student Submissions")

        assignments = get_assignments_by_tutor(st.session_state.user["email"])
        if not assignments:
            st.info("You have no assignments yet.")
            return

        selected = st.selectbox(
            "Select Assignment", assignments,
            format_func=lambda x: x["title"],
        )

        # Assignment policy summary
        strategy_label = (
            "🏆 Best submission" if selected["scoring_strategy"] == "best"
            else "🕐 Latest submission"
        )
        deadline_label = selected["deadline"] or "None"
        if selected["deadline"]:
            try:
                dl = datetime.fromisoformat(selected["deadline"])
                deadline_label = dl.strftime("%d %b %Y, %H:%M UTC")
                if datetime.utcnow() > dl:
                    deadline_label += " ⛔ Closed"
            except ValueError:
                pass

        with st.expander("📋 Assignment details"):
            rubric    = selected["rubric"]
            max_total = sum(c.get("marks", 0) for c in rubric if isinstance(c, dict))
            for crit in rubric:
                if isinstance(crit, dict):
                    st.markdown(
                        f"- **{crit.get('criterion')}** — {crit.get('marks')} marks  \n"
                        f"  _{crit.get('description', '')}_"
                    )
            st.markdown(f"**Total: {max_total} marks**")
            st.markdown("---")
            st.markdown(
                f"**Max submissions:** {selected['max_submissions']}  \n"
                f"**Scoring strategy:** {strategy_label}  \n"
                f"**Deadline:** {deadline_label}  \n"
                f"**Word limits:** "
                f"{selected['min_words'] or '—'} min / "
                f"{selected['max_words'] or '—'} max"
            )

        # Summary table
        all_results = get_all_results_by_assignment(selected["id"])
        if not all_results:
            st.info("No submissions yet.")
            return

        st.markdown(f"**{len(all_results)} submission(s)**")
        st.dataframe(
            [
                {
                    "Student":     r["student_name"],
                    "Email":       r["student_email"],
                    "Score":       f"{r['effective_score']}/{r['max_score']}"
                                   if r["max_score"] else str(r["effective_score"]),
                    "Overridden":  "✅" if r["override_score"] is not None else "—",
                    "Reviewed by": r["reviewed_by"] or "—",
                    "Submitted":   r["submitted_at"][:10],
                }
                for r in all_results
            ],
            use_container_width=True,
        )

        st.markdown("---")
        st.markdown("### Individual Submissions")

        for sub in get_submissions_by_assignment(selected["id"]):
            effective = (
                sub["override_score"] if sub["override_score"] is not None
                else sub["total_score"]
            )
            max_s     = sub["max_score"]
            score_str = (
                f"{effective}/{max_s}" if max_s else str(effective)
            ) if effective is not None else "Unscored"
            reviewed_tag = f"  ✅ {sub['reviewed_by']}" if sub["reviewed_by"] else ""

            with st.expander(
                f"👤 {sub['student_name']} ({sub['student_email']})  "
                f"— {score_str}  |  {sub['date'][:10]}{reviewed_tag}"
            ):
                _submission_detail(sub)

    # ── MANAGE ───────────────────────────────────────────────────────────────
    elif view_mode == "manage":
        _management_panel()
