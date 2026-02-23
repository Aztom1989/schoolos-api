from fastapi import FastAPI, Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from typing import Optional, List
import sqlite3
import os

app = FastAPI(title="SchoolOS API", version="1.0.2")

# ---- Security (Bearer token) ----
bearer_scheme = HTTPBearer(auto_error=False)

APP_TOKEN = os.getenv("APP_TOKEN", "")

def require_token(creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme)):
    # creds contains: scheme="Bearer", credentials="<token>"
    if creds is None or creds.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Missing Bearer token")

    if not APP_TOKEN:
        raise HTTPException(status_code=500, detail="Server misconfigured: APP_TOKEN not set")

    if creds.credentials != APP_TOKEN:
        raise HTTPException(status_code=403, detail="Invalid token")

# ---- Database ----
def db():
    conn = sqlite3.connect("schoolos.db")
    conn.row_factory = sqlite3.Row
    return conn

@app.on_event("startup")
def init_db():
    conn = db()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS students(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        full_name TEXT NOT NULL,
        admission_no TEXT NOT NULL UNIQUE,
        class_id TEXT
    )""")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS attendance_sessions(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        class_id TEXT NOT NULL,
        date TEXT NOT NULL
    )""")

    cur.execute("""
    CREATE TABLE IF NOT EXISTS attendance_records(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL,
        student_id INTEGER NOT NULL,
        status TEXT NOT NULL,
        reason TEXT,
        FOREIGN KEY(session_id) REFERENCES attendance_sessions(id),
        FOREIGN KEY(student_id) REFERENCES students(id)
    )""")

    conn.commit()
    conn.close()

# ---- Health ----
@app.get("/health")
def health():
    return {"ok": True}

# ---- Models ----
class StudentCreate(BaseModel):
    full_name: str
    admission_no: str
    class_id: Optional[str] = None

class AttendanceSessionCreate(BaseModel):
    class_id: str
    date: str  # YYYY-MM-DD

class AttendanceRecord(BaseModel):
    student_id: int
    status: str  # present|absent|late
    reason: Optional[str] = None

class AttendanceSubmit(BaseModel):
    session_id: int
    records: List[AttendanceRecord]

# ---- Endpoints (protected) ----
@app.post("/students", dependencies=[Depends(require_token)])
def create_student(payload: StudentCreate):
    conn = db()
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO students(full_name, admission_no, class_id) VALUES(?,?,?)",
            (payload.full_name, payload.admission_no, payload.class_id),
        )
        conn.commit()
        sid = cur.lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="admission_no already exists")
    finally:
        conn.close()
    return {"id": sid, **payload.model_dump()}

@app.get("/students", dependencies=[Depends(require_token)])
def list_students(class_id: Optional[str] = None):
    conn = db()
    cur = conn.cursor()
    if class_id:
        cur.execute("SELECT * FROM students WHERE class_id = ?", (class_id,))
    else:
        cur.execute("SELECT * FROM students")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows

@app.post("/attendance/sessions", dependencies=[Depends(require_token)])
def create_attendance_session(payload: AttendanceSessionCreate):
    conn = db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO attendance_sessions(class_id, date) VALUES(?,?)",
        (payload.class_id, payload.date),
    )
    conn.commit()
    session_id = cur.lastrowid
    conn.close()
    return {"session_id": session_id}

@app.post("/attendance/records", dependencies=[Depends(require_token)])
def submit_attendance(payload: AttendanceSubmit):
    conn = db()
    cur = conn.cursor()
    for r in payload.records:
        cur.execute(
            "INSERT INTO attendance_records(session_id, student_id, status, reason) VALUES(?,?,?,?)",
            (payload.session_id, r.student_id, r.status, r.reason),
        )
    conn.commit()
    conn.close()
    return {"saved": len(payload.records)}