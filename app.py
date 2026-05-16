import streamlit as st
from auth import login, register
from student import student_dashboard
from tutor import tutor_dashboard
from db import get_assignments_by_tutor, get_submissions_by_assignment

st.set_page_config(page_title="AI LMS", layout="wide")

if "user" not in st.session_state:
    st.session_state.user = None

# ═══════════════════════════════════════════════════════════════════════════
# NOT LOGGED IN
# ═══════════════════════════════════════════════════════════════════════════
if st.session_state.user is None:
    st.title("🎓 AI-Powered LMS")
    st.sidebar.title("Navigation")
    choice = st.sidebar.radio("Go to", ["Login", "Register"])
    if choice == "Login":
        login()
    else:
        register()

# ═══════════════════════════════════════════════════════════════════════════
# LOGGED IN
# ═══════════════════════════════════════════════════════════════════════════
else:
    user = st.session_state.user
    role = user["role"]

    st.sidebar.title("Dashboard")
    st.sidebar.write(f"👤 **{user['name']}**")
    st.sidebar.write(f"Role: `{role}`")
    st.sidebar.markdown("---")

    # ── STUDENT ──────────────────────────────────────────────────────────
    if role == "student":
        page = st.sidebar.radio("Menu", ["Submit Assignment", "Submission History"])
        st.title("🎓 AI-Powered LMS")
        if page == "Submit Assignment":
            student_dashboard(show_history=False)
        else:
            student_dashboard(show_history=True)

    # ── TUTOR ─────────────────────────────────────────────────────────────
    elif role == "tutor":
        assignments = get_assignments_by_tutor(user["email"])

        # Live unreviewed count for the sidebar badge
        total_unreviewed = 0
        for asgn in assignments:
            subs = get_submissions_by_assignment(asgn["id"])
            total_unreviewed += sum(1 for s in subs if s["reviewed_by"] is None)

        view_label = (
            f"View Submissions ({total_unreviewed} unreviewed)"
            if total_unreviewed > 0 else "View Submissions"
        )

        page = st.sidebar.radio(
            "Menu",
            ["Create Assignment", "Edit Assignment", view_label, "Manage"]
        )

        st.title("🎓 AI-Powered LMS")

        if page == "Create Assignment":
            tutor_dashboard(view_mode="create")
        elif page == "Edit Assignment":
            tutor_dashboard(view_mode="edit")
        elif page.startswith("View Submissions"):
            tutor_dashboard(view_mode="view")
        else:
            tutor_dashboard(view_mode="manage")

    # ── LOGOUT ────────────────────────────────────────────────────────────
    st.sidebar.markdown("---")
    if st.sidebar.button("Logout"):
        st.session_state.user = None
        st.rerun()
