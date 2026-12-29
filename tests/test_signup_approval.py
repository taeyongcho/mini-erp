"""가입 승인제 시험. 실제 data/erp.db 는 건드리지 않고 메모리 DB 로 돈다."""
import os
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models  # noqa: E402
from database import Base, get_db  # noqa: E402
from main import app  # noqa: E402
from routers import auth  # noqa: E402

ADMIN = {"email": "root@example.com", "password": "test-admin-pass"}
APPLY = {"company_name": "새 업체", "name": "신청자", "email": "new@example.com", "password": "test-user-pass"}
LOGIN = {"email": APPLY["email"], "password": APPLY["password"]}


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    def override():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override
    monkeypatch.setattr(auth, "SUPERADMIN_EMAIL", ADMIN["email"])
    monkeypatch.setattr(auth, "SUPERADMIN_PASS", ADMIN["password"])
    s = Session()
    yield s
    s.close()
    app.dependency_overrides.clear()


@pytest.fixture
def client(db):
    return TestClient(app)


@pytest.fixture
def admin(client):
    token = client.post("/api/auth/login", json=ADMIN).json()["token"]
    return {"Authorization": "Bearer " + token}


def apply(client, **over):
    return client.post("/api/auth/signup", json={**APPLY, **over})


def test_signup_gives_no_token_and_login_waits_for_approval(client):
    r = apply(client)
    assert r.status_code == 200 and r.json() == {"pending": True}
    r = client.post("/api/auth/login", json=LOGIN)
    assert r.status_code == 403 and "승인" in r.json()["detail"]


def test_wrong_password_does_not_reveal_pending(client):
    apply(client)
    r = client.post("/api/auth/login", json={**LOGIN, "password": "wrong-pass"})
    assert r.status_code == 401


def test_approve_lets_the_applicant_in(client, admin):
    apply(client)
    [c] = client.get("/api/admin/companies", headers=admin).json()
    assert c["pending"] is True and c["applicant"] == {"name": APPLY["name"], "email": APPLY["email"]}
    assert client.post(f"/api/admin/companies/{c['id']}/approve", headers=admin).status_code == 200
    r = client.post("/api/auth/login", json=LOGIN)
    assert r.status_code == 200
    mine = {"Authorization": "Bearer " + r.json()["token"]}
    assert client.get("/api/customers", headers=mine).status_code == 200
    [c] = client.get("/api/admin/companies", headers=admin).json()
    assert c["pending"] is False and c["applicant"] is None


def test_reject_removes_only_the_request(client, admin, db):
    apply(client)
    apply(client, email="keep@example.com")
    ids = [c["id"] for c in client.get("/api/admin/companies", headers=admin).json()]
    assert client.post(f"/api/admin/companies/{ids[0]}/reject", headers=admin).status_code == 200
    assert [u.email for u in db.query(models.User).all()] == ["keep@example.com"]
    assert db.query(models.Company).count() == 1
    assert client.post("/api/auth/login", json=LOGIN).status_code == 401
    assert apply(client).status_code == 200  # 같은 이메일로 다시 신청할 수 있다


def test_suspended_company_is_not_a_request(client, admin, db):
    """정지한 업체는 가입 신청으로 보이지 않고, 거절로 지워지지도 않는다."""
    apply(client)
    cid = client.get("/api/admin/companies", headers=admin).json()[0]["id"]
    client.post(f"/api/admin/companies/{cid}/approve", headers=admin)
    assert client.patch(f"/api/admin/companies/{cid}/active", headers=admin).json()["active"] is False
    assert client.get("/api/admin/companies", headers=admin).json()[0]["pending"] is False
    assert "정지" in client.post("/api/auth/login", json=LOGIN).json()["detail"]
    for action in ("approve", "reject"):
        assert client.post(f"/api/admin/companies/{cid}/{action}", headers=admin).status_code == 409
    assert db.query(models.Company).count() == 1
    assert client.patch(f"/api/admin/companies/{cid}/active", headers=admin).json()["active"] is True
    assert client.post("/api/auth/login", json=LOGIN).status_code == 200


def test_activate_button_cannot_skip_approval(client, admin):
    apply(client)
    cid = client.get("/api/admin/companies", headers=admin).json()[0]["id"]
    assert client.patch(f"/api/admin/companies/{cid}/active", headers=admin).status_code == 409
    assert client.post("/api/auth/login", json=LOGIN).status_code == 403


def test_only_superadmin_can_approve_or_reject(client, admin):
    apply(client)
    apply(client, email="other@example.com")
    first, second = [c["id"] for c in client.get("/api/admin/companies", headers=admin).json()]
    client.post(f"/api/admin/companies/{first}/approve", headers=admin)
    mine = {"Authorization": "Bearer " + client.post("/api/auth/login", json=LOGIN).json()["token"]}
    for action in ("approve", "reject"):
        assert client.post(f"/api/admin/companies/{second}/{action}").status_code == 401
        assert client.post(f"/api/admin/companies/{second}/{action}", headers=mine).status_code == 403
    assert client.post("/api/admin/companies/999/approve", headers=admin).status_code == 404


def test_desktop_exe_still_signs_in_right_away(client, monkeypatch):
    monkeypatch.setattr(auth, "SIGNUP_APPROVAL", False)
    r = apply(client)
    assert r.json()["token"] and client.post("/api/auth/login", json=LOGIN).status_code == 200
