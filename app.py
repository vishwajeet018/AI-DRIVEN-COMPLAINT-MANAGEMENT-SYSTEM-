# app.py
import streamlit as st
import sqlite3
import os
import binascii
import hmac
import hashlib
import contextlib
from collections import Counter
from pathlib import Path
import pandas as pd
import time
import re

# ---------------- Config ----------------
DB_NAME = "railmadad.db"
ALG = "pbkdf2_sha256"
ITERATIONS = 260_000
SALT_BYTES = 16
DEFAULT_ADMIN_PW = "Admin@123"

APP_CWD = Path(os.getcwd())
DB_PATH = str(APP_CWD / DB_NAME)

# ---------------- DB helper ----------------
@contextlib.contextmanager
def db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()

# ---------------- Password hashing ----------------
def _pbkdf2_hash(password: str, salt: bytes, iterations: int = ITERATIONS) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)

def hash_password(password: str) -> str:
    salt = os.urandom(SALT_BYTES)
    dk = _pbkdf2_hash(password, salt, ITERATIONS)
    return f"{ALG}${ITERATIONS}${binascii.hexlify(salt).decode()}${binascii.hexlify(dk).decode()}"

def verify_password(password: str, stored: str) -> bool:
    try:
        alg, iters_str, salt_hex, hash_hex = stored.split("$", 3)
        if alg != ALG:
            return False
        iters = int(iters_str)
        salt = binascii.unhexlify(salt_hex.encode())
        expected = binascii.unhexlify(hash_hex.encode())
        test = _pbkdf2_hash(password, salt, iters)
        return hmac.compare_digest(test, expected)
    except Exception:
        return False

# ---------------- DB init & migrations ----------------
def init_db():
    with db() as conn:
        c = conn.cursor()
        c.execute("""
          CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE,
            password_hash TEXT,
            role TEXT,
            department TEXT
          )
        """)
        c.execute("""
          CREATE TABLE IF NOT EXISTS complaints (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            train_number TEXT,
            text TEXT,
            department TEXT,
            category TEXT,
            priority TEXT,
            status TEXT DEFAULT 'Pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id)
          )
        """)
    migrate_db()

def migrate_db():
    with db() as conn:
        cur = conn.cursor()
        cur.execute("PRAGMA table_info(users)")
        cols = [r[1] for r in cur.fetchall()]
        if "department" not in cols:
            try:
                cur.execute("ALTER TABLE users ADD COLUMN department TEXT")
            except:
                pass

        cur.execute("PRAGMA table_info(complaints)")
        cols = [r[1] for r in cur.fetchall()]
        if "category" not in cols:
            try:
                cur.execute("ALTER TABLE complaints ADD COLUMN category TEXT")
            except:
                pass
        if "priority" not in cols:
            try:
                cur.execute("ALTER TABLE complaints ADD COLUMN priority TEXT")
            except:
                pass
        if "status" not in cols:
            try:
                cur.execute("ALTER TABLE complaints ADD COLUMN status TEXT DEFAULT 'Pending'")
            except:
                pass

# ---------------- Operations ----------------
def add_user(username, password, role="user", department=None):
    with db() as conn:
        cur = conn.execute("SELECT 1 FROM users WHERE username=?", (username,))
        if cur.fetchone():
            raise Exception("Username already exists.")
        pw_hash = hash_password(password)
        conn.execute(
            "INSERT INTO users (username, password_hash, role, department) VALUES (?, ?, ?, ?)",
            (username, pw_hash, role, department)
        )

def get_user(username, password):
    with db() as conn:
        cur = conn.execute("SELECT id, password_hash, role, department FROM users WHERE username=?", (username,))
        row = cur.fetchone()
        if not row:
            return None
        user_id, stored_pw, role, department = row
        if stored_pw and verify_password(password, stored_pw):
            return {"id": user_id, "role": role, "department": department}
        return None

def ensure_default_accounts():
    default_pw = DEFAULT_ADMIN_PW
    with db() as conn:
        cur = conn.execute("SELECT id FROM users WHERE username='superadmin'")
        r = cur.fetchone()
        if not r:
            add_user("superadmin", default_pw, role="superadmin")

        cur = conn.execute("SELECT id FROM users WHERE username='admin'")
        r = cur.fetchone()
        if not r:
            add_user("admin", default_pw, role="admin", department="General")

def add_complaint(user_id, train_number, text, department, category, priority):
    with db() as conn:
        conn.execute(
            "INSERT INTO complaints (user_id, train_number, text, department, category, priority, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, train_number, text, department, category, priority, "Pending")
        )

def fetch_user_complaints(user_id):
    with db() as conn:
        cur = conn.execute("SELECT * FROM complaints WHERE user_id=? ORDER BY created_at DESC", (user_id,))
        return cur.fetchall()

def fetch_department_complaints(department):
    with db() as conn:
        cur = conn.execute("SELECT * FROM complaints WHERE department=? ORDER BY created_at DESC", (department,))
        return cur.fetchall()

def fetch_all_complaints():
    with db() as conn:
        cur = conn.execute("SELECT * FROM complaints ORDER BY created_at DESC")
        return cur.fetchall()

def update_complaint_status(complaint_id, status):
    with db() as conn:
        conn.execute("UPDATE complaints SET status=? WHERE id=?", (status, complaint_id))

# ---------------- Heuristics ----------------
def auto_categorize_department(text):
    text = (text or "").lower()
    if any(w in text for w in ["doctor", "medicine", "injury", "hospital"]):
        return "Medical"
    if any(w in text for w in ["clean", "dirty", "garbage", "toilet"]):
        return "Cleanliness"
    if any(w in text for w in ["ticket", "booking", "refund"]):
        return "Ticketing"
    return "General"

def auto_prioritize(text):
    text = (text or "").lower()
    if any(w in text for w in ["urgent", "critical", "emergency"]):
        return "High"
    if any(w in text for w in ["delay", "problem", "soon"]):
        return "Medium"
    return "Low"

# ---------------- Chatbot (Only Local) ----------------
def local_chatbot_response(user_context, message):
    msg = (message or "").strip().lower()

    if msg in ["hi", "hello", "hey"]:
        return "Hello! I'm your Rail-Madad assistant. Ask 'list my complaints' or 'status of complaint <id>'."

    if "list" in msg and "complaint" in msg:
        rows = fetch_user_complaints(user_context["user_id"])
        if not rows:
            return "You have no complaints."
        return "\n".join([f"ID:{r[0]} Train:{r[2]} Dept:{r[4]} Status:{r[7]}" for r in rows])

    m = re.search(r"status of complaint\s*(\d+)", msg)
    if m:
        cid = int(m.group(1))
        with db() as conn:
            cur = conn.execute("SELECT id, user_id, department, status, text FROM complaints WHERE id=?", (cid,))
            row = cur.fetchone()
            if not row:
                return "Complaint not found."
            return f"Complaint {row[0]} | Dept:{row[2]} | Status:{row[3]}\n{row[4]}"

    return "I can help with 'list my complaints' or 'status of complaint <id>'."

def chatbot_respond(ctx, message):
    return local_chatbot_response(ctx, message)

# ---------------- Init DB ----------------
init_db()
ensure_default_accounts()

# ---------------- UI Theme ----------------
st.set_page_config(page_title="Rail-Madad", page_icon="🚆")

st.markdown("""
<style>
h1 {text-align:center; color:#003366; font-weight:900;}
.stButton>button {
    background-color:#003366; color:white; padding:10px 20px;
    border-radius:8px; font-size:18px; font-weight:bold;
}
.stButton>button:hover {background-color:#0055aa;}
div[data-testid="stMarkdown"] {
    background:white; padding:12px; border-radius:10px; margin-bottom:10px;
}
</style>
""", unsafe_allow_html=True)

# ---------------- Session ----------------
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False

# ---------------- Auth ----------------
st.title("🚆 Rail-Madad")
st.caption("Smart automated complaint system for Indian Railways")

if not st.session_state.logged_in:
    tab1, tab2 = st.tabs(["Login", "Register"])

    with tab1:
        u = st.text_input("Username")
        p = st.text_input("Password", type="password")
        if st.button("Login"):
            user = get_user(u, p)
            if user:
                st.session_state.logged_in = True
                st.session_state.user = user
                st.success("Logged in successfully")
                st.rerun()
            else:
                st.error("Invalid credentials")

    with tab2:
        ru = st.text_input("New Username")
        rp = st.text_input("New Password", type="password")
        rr = st.selectbox("Select Role", ["user", "admin", "superadmin"])
        rd = None
        if rr == "admin":
            rd = st.selectbox("Department", ["Medical", "Cleanliness", "Ticketing", "General"])
        if st.button("Register"):
            try:
                add_user(ru, rp, rr, rd)
                st.success("Registration successful")
            except Exception as e:
                st.error(str(e))

    st.stop()

# ---------------- Logout ----------------
if st.button("Logout"):
    st.session_state.logged_in = False
    st.rerun()

# ---------------- Tabs ----------------
tabs = ["Home", "Chatbot", "Complaints"]
if st.session_state.user["role"] == "superadmin":
    tabs.append("Admin")

tab_home, tab_chat, tab_comp = st.tabs(tabs[:3])

# ---------------- Home ----------------
with tab_home:
    st.header("Welcome to Rail-Madad")
    st.info("Use the chatbot to ask about your complaints.")

    role = st.session_state.user["role"]
    if role == "user":
        with st.expander("Lodge a Complaint"):
            tn = st.text_input("Train Number")
            ct = st.text_area("Complaint Text")
            if st.button("Submit"):
                if tn and ct:
                    dept = auto_categorize_department(ct)
                    pri = auto_prioritize(ct)
                    add_complaint(st.session_state.user["id"], tn, ct, dept, "General", pri)
                    st.success(f"Submitted | Dept:{dept} | Priority:{pri}")
                else:
                    st.error("Enter all details")

# ---------------- Chatbot ----------------
with tab_chat:
    st.header("Chatbot")
    if "chat" not in st.session_state:
        st.session_state.chat = []

    for who, msg in st.session_state.chat:
        st.write(f"**{who}:** {msg}")

    user_msg = st.text_input("Message")
    if st.button("Send"):
        ctx = st.session_state.user
        st.session_state.chat.append(("You", user_msg))
        reply = chatbot_respond(ctx, user_msg)
        st.session_state.chat.append(("Assistant", reply))
        st.rerun()

# ---------------- Complaints ----------------
with tab_comp:
    role = st.session_state.user["role"]

    if role == "user":
        rows = fetch_user_complaints(st.session_state.user["id"])
        st.header("My Complaints")
        for r in rows:
            st.info(f"ID:{r[0]} | Train:{r[2]} | Dept:{r[4]} | Status:{r[7]}\n{r[3]}")

    if role == "admin":
        dept = st.session_state.user["department"]
        rows = fetch_department_complaints(dept)
        st.header(f"{dept} Department Complaints")
        for r in rows:
            with st.expander(f"ID:{r[0]} | Train:{r[2]} | Status:{r[7]}"):
                new = st.selectbox("Update Status", ["Pending", "Resolved", "Rejected"], index=["Pending","Resolved","Rejected"].index(r[7]), key=f"a{r[0]}")
                if st.button("Update", key=f"au{r[0]}"):
                    update_complaint_status(r[0], new)
                    st.success("Updated")
                    st.rerun()

# ---------------- Admin (Superadmin) ----------------
if len(tabs) > 3:
    with st.tabs(tabs)[3]:
        st.header("Superadmin — All Complaints")
        rows = fetch_all_complaints()
        for r in rows:
            st.info(f"ID:{r[0]} | Dept:{r[4]} | Train:{r[2]} | Status:{r[7]}")
