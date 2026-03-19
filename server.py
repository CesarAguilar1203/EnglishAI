from datetime import datetime, timedelta
from typing import Optional, Dict, List

import io
import os
import logging
import uuid
import requests
from fastapi import FastAPI, Depends, UploadFile, File, HTTPException, status
from fastapi.responses import StreamingResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from database import engine, Base, sessionLocal
from models.user import User
from models.conversation import Conversation
from ai_agent import get_recent_messages, evaluate_level, get_messages_for_analysis
from voice import speech_to_text, text_to_speech
from config import settings

Base.metadata.create_all(bind=engine)

app = FastAPI()

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")
pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")

# In-memory refresh token and rate limit token store (replace with Redis in prod)
refresh_tokens: Dict[str, Dict] = {}
request_counts: Dict[int, List[datetime]] = {}


class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    username: Optional[str] = None


class UserOut(BaseModel):
    id: int
    username: str
    role: str
    level: str
    total_messages: int


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=6, max_length=128)


class ChatRequest(BaseModel):
    mode: str
    message: str = Field(..., min_length=1, max_length=500)


class SpeakResponse(BaseModel):
    ai_response: str
    level: str


def get_db():
    db = sessionLocal()
    try:
        yield db
    finally:
        db.close()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def get_user(db: Session, username: str) -> Optional[User]:
    return db.query(User).filter(User.username == username).first()


def authenticate_user(db: Session, username: str, password: str) -> Optional[User]:
    user = get_user(db, username)
    if not user or not verify_password(password, user.password):
        return None
    return user


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=settings.access_token_expire_minutes)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)
    return encoded_jwt


def create_refresh_token(username: str) -> str:
    token = str(uuid.uuid4())
    refresh_tokens[token] = {
        "username": username,
        "expires": datetime.utcnow() + timedelta(days=settings.refresh_token_expire_days),
    }
    return token


def consume_refresh_token(token: str) -> Optional[str]:
    record = refresh_tokens.get(token)
    if not record:
        return None
    if record["expires"] < datetime.utcnow():
        del refresh_tokens[token]
        return None
    # One-time use
    del refresh_tokens[token]
    return record["username"]


def check_rate_limit(user_id: int):
    now = datetime.utcnow()
    window = timedelta(seconds=settings.rate_limit_seconds)
    user_requests = request_counts.get(user_id, [])
    # keep only requests in window
    user_requests = [r for r in user_requests if now - r < window]
    if len(user_requests) >= settings.rate_limit_requests:
        raise HTTPException(status_code=429, detail="Too many requests")
    user_requests.append(now)
    request_counts[user_id] = user_requests


async def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        username: Optional[str] = payload.get("sub")
        if username is None:
            raise credentials_exception
        token_data = TokenData(username=username)
    except JWTError:
        raise credentials_exception
    user = get_user(db, username=token_data.username)
    if user is None:
        raise credentials_exception
    return user


def require_role(current_user: User, roles: List[str]):
    if current_user.role not in roles:
        raise HTTPException(status_code=403, detail="Forbidden")


@app.get("/")
def home():
    return {"message": "English AI Server Running 🚀"}


@app.post("/register", response_model=UserOut)
def register(data: RegisterRequest, db: Session = Depends(get_db)):
    existing = get_user(db, data.username)
    if existing:
        raise HTTPException(status_code=400, detail="User already exists")

    hashed = hash_password(data.password)
    user = User(username=data.username, password=hashed, role="user", total_messages=0, level="A1")

    db.add(user)
    db.commit()
    db.refresh(user)

    return UserOut(id=user.id, username=user.username, role=user.role, level=user.level, total_messages=user.total_messages)


@app.post("/token", response_model=Dict[str, str])
def login_access_token(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = authenticate_user(db, form_data.username, form_data.password)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect username or password", headers={"WWW-Authenticate": "Bearer"})

    access_token_expires = timedelta(minutes=settings.access_token_expire_minutes)
    access_token = create_access_token(data={"sub": user.username}, expires_delta=access_token_expires)
    refresh_token = create_refresh_token(user.username)

    return {"access_token": access_token, "refresh_token": refresh_token, "token_type": "bearer"}


@app.post("/refresh", response_model=Dict[str, str])
def refresh_token(refresh_token: str):
    username = consume_refresh_token(refresh_token)
    if not username:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")

    access_token_expires = timedelta(minutes=settings.access_token_expire_minutes)
    access_token = create_access_token(data={"sub": username}, expires_delta=access_token_expires)
    new_refresh_token = create_refresh_token(username)
    return {"access_token": access_token, "refresh_token": new_refresh_token, "token_type": "bearer"}


@app.post("/logout")
def logout(refresh_token: str):
    if refresh_token in refresh_tokens:
        del refresh_tokens[refresh_token]
    return {"message": "Logged out"}


@app.get("/me", response_model=UserOut)
def read_users_me(current_user: User = Depends(get_current_user)):
    return UserOut(id=current_user.id, username=current_user.username, role=current_user.role, level=current_user.level, total_messages=current_user.total_messages)


@app.get("/users", response_model=List[UserOut])
def list_users(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_role(current_user, ["admin"])
    users = db.query(User).all()
    return [UserOut(id=u.id, username=u.username, role=u.role, level=u.level, total_messages=u.total_messages) for u in users]


@app.get("/history")
def get_history(limit: int = 20, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_role(current_user, ["admin", "user"])
    conversations = (
        db.query(Conversation)
        .filter(Conversation.user_id == current_user.id)
        .order_by(Conversation.id.desc())
        .limit(limit)
        .all()
    )
    return [
        {"id": c.id, "mode": c.mode, "message": c.message, "response": c.response}
        for c in reversed(conversations)
    ]


def generate_ai_response(system_prompt: str, history: str, message: str) -> str:
    try:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Conversation history:\n{history}\nUser: {message}"},
        ]
        logger.info("Sending request to LLM for user message")

        response = requests.post(
            settings.lm_studio_url,
            json={"model": "local-model", "messages": messages, "temperature": 0.6},
            timeout=45,
        )
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"]
    except Exception as e:
        print("AI Error:", e)
        return "The AI is temporarily unavailable."


VALID_MODES = {"interview", "daily", "teacher"}


@app.post("/chat")
def chat(data: ChatRequest, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    require_role(current_user, ["admin", "user"])
    check_rate_limit(current_user.id)

    if data.mode not in VALID_MODES:
        raise HTTPException(status_code=400, detail=f"Mode must be one of {', '.join(VALID_MODES)}")

    system_prompt = {
        "interview": "You are an interviewer conducting a job interview in English. Ask professional questions. Correct grammar mistakes.",
        "daily": "You are having a casual daily conversation in English. Keep it natural and friendly. Correct mistakes gently.",
        "teacher": "You are an English speaking teacher. Correct grammar and continue the conversation.",
    }[data.mode]

    history = get_recent_messages(current_user.id, db)
    ai_response = generate_ai_response(system_prompt, history, data.message)

    logger.info("Chat response for user %s in mode %s", current_user.username, data.mode)

    conversation = Conversation(user_id=current_user.id, mode=data.mode, message=data.message, response=ai_response)
    db.add(conversation)

    current_user.total_messages += 1
    if current_user.total_messages % 10 == 0:
        messages_analysis = get_messages_for_analysis(current_user.id, db)
        current_user.level = evaluate_level(messages_analysis)

    db.commit()

    return {"response": ai_response, "level": current_user.level}


@app.post("/speak", response_model=SpeakResponse)
async def speak(mode: str, file: UploadFile = File(...), db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    require_role(current_user, ["admin", "user"])
    check_rate_limit(current_user.id)

    file_bytes = await file.read()
    user_message = speech_to_text(file_bytes)

    chat_data = ChatRequest(mode=mode, message=user_message)
    chat_response = chat(chat_data, db=db, current_user=current_user)

    audio_buffer = text_to_speech(chat_response["response"])

    # streaming or returning URL can be better in prod. Keep streaming for now.
    return StreamingResponse(
        audio_buffer,
        media_type="audio/wav",
        headers={"User-Text": user_message, "AI-Text": chat_response["response"]},
    )
