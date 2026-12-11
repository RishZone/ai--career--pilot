
import io
import logging
import time
import uuid
from datetime import timedelta

import bcrypt
import jwt
from docx import Document
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field
from pypdf import PdfReader
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from . import ai
from .config import settings
from .db import Analysis, User, get_db, now

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)
log = logging.getLogger("career")

app = FastAPI(title="AI Career Pilot")
bearer = HTTPBearer()

MAX_BYTES = 2 * 1024 * 1024


@app.middleware("http")
async def observe(request: Request, call_next):
    rid, start = uuid.uuid4().hex[:8], time.perf_counter()

    response = await call_next(request)

    log.info(
        "%s %s %s %s %.0fms",
        rid,
        request.method,
        request.url.path,
        response.status_code,
        (time.perf_counter() - start) * 1000
    )

    response.headers["X-Request-ID"] = rid
    response.headers["X-Content-Type-Options"] = "nosniff"

    return response


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=72)


def token_for(user):
    exp = now() + timedelta(minutes=settings.token_minutes)

    token = jwt.encode(
        {"sub": str(user.id), "exp": exp},
        settings.jwt_secret,
        "HS256"
    )

    return {"access_token": token}


def current_user(
    c: HTTPAuthorizationCredentials = Depends(bearer),
    db=Depends(get_db)
):
    try:
        claims = jwt.decode(
            c.credentials,
            settings.jwt_secret,
            algorithms=["HS256"]
        )

        user = db.get(User, int(claims["sub"]))

    except (jwt.PyJWTError, KeyError, ValueError):
        user = None

    if not user:
        raise HTTPException(401, "Please sign in again")

    return user


@app.post("/api/register", status_code=201)
def register(body: Credentials, db=Depends(get_db)):
    if len(body.password.encode()) > 72:
        raise HTTPException(422, "Password is too long")

    user = User(
        email=body.email.lower(),
        password_hash=bcrypt.hashpw(
            body.password.encode(),
            bcrypt.gensalt()
        ).decode()
    )

    db.add(user)

    try:
        db.commit()
        db.refresh(user)

    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Email already registered")

    return token_for(user)


@app.post("/api/login")
def login(body: Credentials, db=Depends(get_db)):
    user = db.scalar(
        select(User).where(User.email == body.email.lower())
    )

    raw = body.password.encode()

    if (
        not user
        or len(raw) > 72
        or not bcrypt.checkpw(raw, user.password_hash.encode())
    ):
        raise HTTPException(401, "Wrong email or password")

    return token_for(user)


def extract(name: str, data: bytes) -> str:
    try:
        if name.endswith(".pdf"):
            return "\n".join(
                p.extract_text() or ""
                for p in PdfReader(io.BytesIO(data)).pages[:10]
            )

        if name.endswith(".docx"):
            doc = Document(io.BytesIO(data))

            cells = [
                c.text
                for t in doc.tables
                for r in t.rows
                for c in r.cells
            ]

            return "\n".join(
                [p.text for p in doc.paragraphs] + cells
            )

        if name.endswith(".txt"):
            return data.decode("utf-8")

    except Exception:
        log.warning("Unreadable upload", exc_info=True)
        raise HTTPException(422, "Could not read that file")

    raise HTTPException(415, "Upload a PDF, DOCX or TXT file")


@app.post("/api/analyses", status_code=201)
def analyze(
    resume: UploadFile = File(),
    jd: str = Form(min_length=50, max_length=15000),
    user=Depends(current_user),
    db=Depends(get_db),
    llm=Depends(ai.get_llm)
):
    # Hourly limit per user
    since = now() - timedelta(hours=1)

    used = db.scalar(
        select(func.count()).select_from(Analysis).where(
            Analysis.user_id == user.id,
            Analysis.created_at > since
        )
    )

    if used >= settings.hourly_analyses:
        raise HTTPException(
            429,
            "Hourly limit reached. Try again later"
        )

    # Daily limit across all users
    total = db.scalar(
        select(func.count()).select_from(Analysis).where(
            Analysis.created_at > now() - timedelta(days=1)
        )
    )

    if total >= settings.daily_total:
        raise HTTPException(
            429,
            "Daily limit reached. Try again tomorrow"
        )

    # Read uploaded resume
    data = resume.file.read(MAX_BYTES + 1)

    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File must be under 2 MB")

    content = extract(
        (resume.filename or "").lower(),
        data
    ).strip()

    if not 50 <= len(content) <= 30000:
        raise HTTPException(
            422,
            "Resume text is empty, scanned or too long"
        )

    # Run AI pipeline
    try:
        result = ai.run(content, jd, llm)

    except Exception:
        log.exception("AI pipeline failed")
        raise HTTPException(502, "AI service failed. Try again")

    # Save analysis
    row = Analysis(
        user_id=user.id,
        result=result
    )

    db.add(row)
    db.commit()
    db.refresh(row)

    return {"id": row.id, **result}


@app.get("/api/analyses/{analysis_id}")
def get_analysis(
    analysis_id: int,
    user=Depends(current_user),
    db=Depends(get_db)
):
    row = db.get(Analysis, analysis_id)

    if not row or row.user_id != user.id:
        raise HTTPException(404, "Not found")

    return {"id": row.id, **row.result}


@app.get("/health")
def health(db=Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


app.mount(
    "/",
    StaticFiles(directory="static", html=True),
    name="static"
)

