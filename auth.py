import streamlit as st
import bcrypt
from db import get_user_by_email, create_user


# ---------------- PASSWORD UTILS ----------------
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())


# ---------------- LOGIN ----------------
def login():
    st.subheader("Login")

    email = st.text_input("Email")
    password = st.text_input("Password", type="password")

    if st.button("Login"):
        user = get_user_by_email(email)

        if user and verify_password(password, user["password"]):
            st.session_state.user = {
                "id": user["id"],
                "name": user["name"],
                "email": user["email"],
                "role": user["role"]
            }
            st.success("Logged in successfully")
            st.rerun()
        else:
            st.error("Invalid email or password")


# ---------------- REGISTER ----------------
def register():
    st.subheader("Register")

    name = st.text_input("Name")
    email = st.text_input("Email")
    password = st.text_input("Password", type="password")
    role = st.selectbox("Role", ["student", "tutor"])

    if st.button("Register"):
        if not name or not email or not password:
            st.warning("All fields are required")
            return

        hashed = hash_password(password)

        try:
            create_user(name, email, hashed, role)
            st.success("Account created successfully")
        except Exception as e:
            st.error("User may already exist")