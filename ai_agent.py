from sqlalchemy.orm import Session
from models.conversation import Conversation
from openai import OpenAI
import requests

OLLAMA_URL = "http://localhost:11434/api/generate"
def evaluate_level(messages):
    prompt = f"""
Analyze the English level of the user based on these messages.

Messages:
{messages}

Return only one level from this list:
A1, A2, B1, B2, C1
"""

    completion = client.chat.completions.create(
    model="local-model",
    messages=[
        {"role": "system", "content": "You analyze the English level of a user."},
        {"role": "user", "content": prompt}
    ],
    temperature=0.2
)

    return completion.choices[0].message.content.strip()

client = OpenAI(
    base_url="http://localhost:1234/v1",
    api_key="lm-studio"
)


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