from sqlalchemy.orm import Session
from models.conversation import Conversation
import os
import requests
from config import settings


def evaluate_level(messages):
    system_prompt = "You analyze the English level of a user. Return one of A1,A2,B1,B2,C1."
    payload = {
        "model": "local-model",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Analyze these messages:\n{messages}"},
        ],
        "temperature": 0.2,
    }
    try:
        response = requests.post(settings.lm_studio_url, json=payload, timeout=30)
        response.raise_for_status()
        data = response.json()
        answer = data.get("choices", [])[0].get("message", {}).get("content", "A1").strip()
        if answer not in {"A1", "A2", "B1", "B2", "C1"}:
            return "A1"
        return answer
    except Exception:
        return "A1"


def get_recent_messages(user_id: int, db: Session, limit: int = 5):
    conversations = (
        db.query(Conversation)
        .filter(Conversation.user_id == user_id)
        .order_by(Conversation.id.desc())
        .limit(limit)
        .all()
    )

    history = ""
    for c in reversed(conversations):
        history += f"User: {c.message}\nAI: {c.response}\n"

    return history


def get_messages_for_analysis(user_id, db):
    conversations = (
        db.query(Conversation)
        .filter(Conversation.user_id == user_id)
        .order_by(Conversation.id.desc())
        .limit(15)
        .all()
    )

    return "\n".join([c.message for c in conversations])


def get_recent_messages(user_id: int, db: Session, limit: int = 5):
    conversations = (
        db.query(Conversation)
        .filter(Conversation.user_id == user_id)
        .order_by(Conversation.id.desc())
        .limit(limit)
        .all()
    )

    history = ""
    for c in reversed(conversations):
        history += f"User: {c.message}\nAI: {c.response}\n"

    return history

def get_messages_for_analysis(user_id, db):
    conversations = (
        db.query(Conversation)
        .filter(Conversation.user_id == user_id)
        .order_by(Conversation.id.desc())
        .limit(15)
        .all()
    )

    text = ""
    for c in conversations:
        text += c.message + "\n"

    return text