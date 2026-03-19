import os
import pytest
from fastapi.testclient import TestClient

from server import app
from database import engine, Base

client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


def test_register_and_login():
    response = client.post("/register", json={"username": "testuser", "password": "testpass"})
    assert response.status_code == 200
    data = response.json()
    assert data["username"] == "testuser"

    response = client.post("/token", data={"username": "testuser", "password": "testpass"})
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data


def test_protected_endpoints_require_auth():
    response = client.get("/me")
    assert response.status_code == 401


def test_chat_flow():
    client.post("/register", json={"username": "user1", "password": "testpass"})
    token_response = client.post("/token", data={"username": "user1", "password": "testpass"}).json()
    token = token_response["access_token"]

    headers = {"Authorization": f"Bearer {token}"}
    chat_response = client.post("/chat", json={"mode": "daily", "message": "Hello"}, headers=headers)
    assert chat_response.status_code == 200
    assert "response" in chat_response.json()

    history_response = client.get("/history", headers=headers)
    assert history_response.status_code == 200
    assert len(history_response.json()) >= 1
