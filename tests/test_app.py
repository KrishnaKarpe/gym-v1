import csv
import io
import os
import tempfile
import pytest

from app import create_app
from app.storage import CSVStorage
from app.utils import parse_money
from app.services import membership_for_member


@pytest.fixture
def app(tmp_path):
    data = tmp_path / "data"
    backups = tmp_path / "backups"
    application = create_app({
        "TESTING": True,
        "DATA_DIR": str(data),
        "BACKUP_DIR": str(backups),
        "ADMIN_USERNAME": "lifefitgym",
        "ADMIN_PASSWORD": "Kris123",
        "SESSION_INACTIVITY_MINUTES": 30,
        "EXPIRY_WARNING_DAYS": 5,
        "APP_TIMEZONE": "UTC",
    })
    application.extensions["storage"] = CSVStorage(str(data), str(backups))
    return application


@pytest.fixture
def client(app):
    return app.test_client()


def login(client):
    return client.post("/login", data={"username":"lifefitgym","password":"Kris123"})


def test_login_success_and_failure(client):
    response = login(client)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/members")
    client.get("/logout")
    response = client.post("/login", data={"username":"bad","password":"bad"})
    assert response.status_code == 401


def test_auth_required(client):
    response = client.get("/members")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_member_create_and_status(client, app):
    login(client)
    with client.session_transaction() as session:
        token = session["csrf_token"]
    response = client.post("/members/new", data={
        "csrf_token":token,"full_name":"Jane Doe","phone":"+91 12345","join_date":"2026-12-16",
        "member_status":"inactive","club_type_id":"CLUB-STANDARD","notes":"Unicode योग"
    })
    assert response.status_code == 302
    members = app.extensions["storage"].read("members.csv")
    assert len(members) == 1
    assert members[0]["member_status"] == "inactive"
    assert members[0]["full_name"] == "Jane Doe"


def test_csrf_rejected(client):
    login(client)
    response = client.post("/members/new", data={"full_name":"No Token"})
    assert response.status_code == 403


def test_decimal_validation():
    assert parse_money("12.34") == __import__("decimal").Decimal("12.34")
    assert parse_money("12.345") is None
    assert parse_money("-1") is None


def test_attendance_uniqueness(client, app):
    login(client)
    with client.session_transaction() as session:
        token = session["csrf_token"]
    client.post("/members/new", data={"csrf_token":token,"full_name":"Unique Member","member_status":"inactive","club_type_id":"CLUB-STANDARD"})
    member_id = app.extensions["storage"].read("members.csv")[0]["member_id"]
    for _ in range(2):
        client.post("/attendance", data={"csrf_token":token,"member_id":member_id,"attendance_date":"2026-12-16","check_in_time":"08:00"})
    rows = app.extensions["storage"].read("attendance.csv")
    assert len(rows) == 1


def test_csv_unicode_and_quoting(app):
    storage = app.extensions["storage"]
    storage.write("members.csv",[{"member_id":"MEM-1","full_name":"Doe, “Jane”","phone":"000","join_date":"2026-12-16","member_status":"inactive","club_type_id":"","notes":"line 1\nline 2","is_archived":"false","created_at":"2026-12-16T00:00:00+00:00","updated_at":"2026-12-16T00:00:00+00:00"}])
    row = storage.read("members.csv")[0]
    assert row["full_name"] == "Doe, “Jane”"
    assert row["notes"] == "line 1\nline 2"
