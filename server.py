from database import engine, Base, sessionLocal
from models.user import User
from fastapi import FastAPI, Depends, UploadFile, File, HTTPException
from sqlalchemy.orm import Session
from models.conversation import Conversation
from ai_agent import get_recent_messages, evaluate_level, get_messages_for_analysis
from voice import speech_to_text, text_to_speech
from passlib.context import CryptContext
from fastapi.responses import StreamingResponse
import requests
import uuid
import os

Base.metadata.create_all(bind=engine)

app = FastAPI()

LM_STUDIO_URL = "http://localhost:1234/v1/chat/completions"

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


@app.get("/")
def home():
    return {"message": "English AI Server Running 🚀"}


def get_db():
    db = sessionLocal()
    try:
        yield db
    finally:
        db.close()


def hash_password(password: str):
    return pwd_context.hash(password)


def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)


@app.post("/register")
def register(username: str, password: str, db: Session = Depends(get_db)):

    existing = db.query(User).filter(User.username == username).first()
    if existing:
        raise HTTPException(status_code=400, detail="User already exists")

    hashed = hash_password(password)

    user = User(
        username=username,
        password=hashed,
        total_messages=0,
        level="A1"
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    return {"message": "User created", "user_id": user.id}


@app.post("/login")
def login(username: str, password: str, db: Session = Depends(get_db)):

    user = db.query(User).filter(User.username == username).first()

    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    if not verify_password(password, user.password):
        raise HTTPException(status_code=401, detail="Invalid password")

    return {
        "message": "Login successful",
        "user_id": user.id,
        "level": user.level
    }


def generate_ai_response(system_prompt, history, message):
    try:
        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": f"Conversation history:\n{history}\nUser: {message}"
            }
        ]

        response = requests.post(
            LM_STUDIO_URL,
            json={
                "model": "local-model",
                "messages": messages,
                "temperature": 0.6
            },
            timeout=45
        )

        data = response.json()

        return data["choices"][0]["message"]["content"]

    except Exception as e:
        print("AI Error:", e)
        return "The AI is temporarily unavailable."


@app.post("/chat")
def chat(user_id: int, mode: str, message: str, db: Session = Depends(get_db)):

    if len(message) > 500:
        raise HTTPException(status_code=400, detail="Message too long")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if mode == "interview":
        system_prompt = """
You are an interviewer conducting a job interview in English.
Ask professional questions.
Correct grammar mistakes.
"""
    elif mode == "daily":
        system_prompt = """
You are having a casual daily conversation in English.
Keep it natural and friendly.
Correct mistakes gently.
"""
    else:
        system_prompt = """
You are an English speaking teacher.
Correct grammar and continue the conversation.
"""

    history = get_recent_messages(user_id, db)

    ai_response = generate_ai_response(system_prompt, history, message)

    conversation = Conversation(
        user_id=user_id,
        mode=mode,
        message=message,
        response=ai_response
    )

    db.add(conversation)

    user.total_messages += 1

    if user.total_messages % 10 == 0:
        messages_analysis = get_messages_for_analysis(user_id, db)
        level = evaluate_level(messages_analysis)
        user.level = level

    db.commit()

    return {"response": ai_response}



@app.post("/speak")
async def speak(user_id: int, mode: str, file: UploadFile = File(...), db: Session = Depends(get_db)):

    file_bytes = await file.read()

    user_message = speech_to_text(file_bytes)

    chat_response = chat(
        user_id=user_id,
        mode=mode,
        message=user_message,
        db=db
    )

    audio_buffer = text_to_speech(chat_response["response"])

    return StreamingResponse(
        audio_buffer,
        media_type="audio/wav",
        headers={
            "User-Text": user_message,
            "AI-Text": chat_response["response"]
        }
    )