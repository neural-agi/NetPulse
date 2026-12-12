import os
from unittest.mock import patch
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
os.environ.setdefault("NETPULSE_DATABASE_URL", "postgresql+psycopg://test:test@localhost/test")

from app.main import create_app

def test_live_does_not_require_database() -> None:
    with patch("app.api.health.check_database_connection", side_effect=AssertionError):
        response = TestClient(create_app()).get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "alive"}

def test_ready_when_database_is_available() -> None:
    with patch("app.api.health.check_database_connection"):
        response = TestClient(create_app()).get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}

def test_ready_returns_unavailable_without_database_details() -> None:
    error = OperationalError("connect", {}, Exception("private connection details"))
    with patch("app.api.health.check_database_connection", side_effect=error):
        response = TestClient(create_app()).get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json() == {"detail": {"status": "unavailable", "dependency": "database"}}
    assert "private connection details" not in response.text
