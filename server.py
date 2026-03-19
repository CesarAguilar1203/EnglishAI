from datetime import datetime, timedelta
from typing import Optional, List
import os
import uuid

import requests
from fastapi import FastAPI, Depends, UploadFile, File, HTTPException, status
from fastapi.responses import StreamingResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from database import engine, Base, sessionLocal
from models.user import User
from models.conversation import Conversation
from ai_agent import get_recent_messages, evaluate_level, get_messages_for_analysis
from voice import speech_to_text, text_to_speech
from pydantic import BaseModel

# Database init
Base.metadata.create_all(bind=engine)

app = FastAPI()

LM_STUDIO_URL = os.getenv("LM_STUDIO_URL", "http://localhost:1234/v1/chat/completions")

SECRET_KEY = os.getenv("SECRET_KEY", "6f8ca81e45f95a0c3d19cfef02b7c8efaef1a5a1f0e9ebc60d97290c1c1a4e2a")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")


class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    username: Optional[str] = None


class UserOut(BaseModel):
    id: int
    username: str
    level: str
    total_messages: int


def get_db():
    db = sessionLocal()
    try:
        yield db
    finally:
        db.close()


def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)


def hash_password(password: str):
    return pwd_context.hash(password)


def get_user(db: Session, username: str):
    return db.query(User).filter(User.username == username).first()


def authenticate_user(db: Session, username: str, password: str):
    user = get_user(db, username)
    if not user or not verify_password(password, user.password):
        return None
    return user


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


async def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
        token_data = TokenData(username=username)
    except JWTError:
        raise credentials_exception
    user = get_user(db, username=token_data.username)
    if user is None:
        raise credentials_exception
    return user


@app.get("/")
def home():
    return {"message": "English AI Server Running 🚀"}


@app.post("/register", response_model=UserOut)
def register(username: str, password: str, db: Session = Depends(get_db)):
    existing = get_user(db, username)
    if existing:
        raise HTTPException(status_code=400, detail="User already exists")

    hashed = hash_password(password)
    user = User(username=username, password=hashed, total_messages=0, level="A1")

    db.add(user)
    db.commit()
    db.refresh(user)

    return UserOut(id=user.id, username=user.username, level=user.level, total_messages=user.total_messages)


@app.post("/token", response_model=Token)
def login_access_token(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = authenticate_user(db, form_data.username, form_data.password)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect username or password", headers={"WWW-Authenticate": "Bearer"})

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(data={"sub": user.username}, expires_delta=access_token_expires)

    return {"access_token": access_token, "token_type": "bearer"}


@app.get("/me", response_model=UserOut)
def read_users_me(current_user: User = Depends(get_current_user)):
    return UserOut(id=current_user.id, username=current_user.username, level=current_user.level, total_messages=current_user.total_messages)


@app.get("/history")
def get_history(limit: int = 20, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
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


def generate_ai_response(system_prompt, history, message):
    try:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Conversation history:\n{history}\nUser: {message}"},
        ]

        response = requests.post(
            LM_STUDIO_URL,
            json={"model": "local-model", "messages": messages, "temperature": 0.6},
            timeout=45,
        )

        data = response.json()
        return data["choices"][0]["message"]["content"]
    except Exception as e:
        print("AI Error:", e)
        return "The AI is temporarily unavailable."


VALID_MODES = {"interview", "daily", "teacher"}


@app.post("/chat")
def chat(mode: str, message: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if len(message) > 500:
        raise HTTPException(status_code=400, detail="Message too long")

    if mode not in VALID_MODES:
        raise HTTPException(status_code=400, detail=f"Mode must be one of {', '.join(VALID_MODES)}")

    system_prompt = {
        "interview": "You are an interviewer conducting a job interview in English. Ask professional questions. Correct grammar mistakes.",
        "daily": "You are having a casual daily conversation in English. Keep it natural and friendly. Correct mistakes gently.",
        "teacher": "You are an English speaking teacher. Correct grammar and continue the conversation.",
    }[mode]

    history = get_recent_messages(current_user.id, db)
    ai_response = generate_ai_response(system_prompt, history, message)

    conversation = Conversation(user_id=current_user.id, mode=mode, message=message, response=ai_response)
    db.add(conversation)

    current_user.total_messages += 1

    if current_user.total_messages % 10 == 0:
        messages_analysis = get_messages_for_analysis(current_user.id, db)
        current_user.level = evaluate_level(messages_analysis)

    db.commit()

    return {"response": ai_response, "level": current_user.level}


@app.post("/speak")
async def speak(mode: str, file: UploadFile = File(...), db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    file_bytes = await file.read()

    user_message = speech_to_text(file_bytes)
    chat_response = chat(mode=mode, message=user_message, db=db, current_user=current_user)

    audio_buffer = text_to_speech(chat_response["response"])

    return StreamingResponse(
        audio_buffer,
        media_type="audio/wav",
        headers={"User-Text": user_message, "AI-Text": chat_response["response"]},
    )
