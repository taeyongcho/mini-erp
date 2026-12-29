"""로그인 없이 쓸 수 있는 기능과 내줄 수 있는 파일의 범위를 확인한다."""
import os
import sys

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from main import app, find_static_file  # noqa: E402
from routers.auth import get_current, make_token  # noqa: E402

OPEN = {"/api/auth/login", "/api/auth/signup"}


def needs_login(dependant):
    return any(d.call is get_current or needs_login(d) for d in dependant.dependencies)


def test_every_api_needs_login_except_login_and_signup():
    api = [r for r in app.routes if isinstance(r, APIRoute) and r.path.startswith("/api/")]
    assert len(api) > 40
    assert {r.path for r in api if not needs_login(r.dependant)} == OPEN


def test_pdf_to_items_needs_company_login():
    client = TestClient(app)
    url, pdf = "/api/convert/pdf-to-items", {"file": ("a.pdf", b"x", "application/pdf")}
    assert client.post(url, files=pdf).status_code == 401
    assert client.post(url, files=pdf, headers={"Authorization": "Bearer wrong"}).status_code == 401

    class Admin:
        id, company_id, role = 0, None, "superadmin"

    assert client.post(url, files=pdf, headers={"Authorization": "Bearer " + make_token(Admin)}).status_code == 403


@pytest.fixture
def root(tmp_path):
    (tmp_path / "dist" / "assets").mkdir(parents=True)
    (tmp_path / "dist" / "index.html").write_text("화면")
    (tmp_path / "dist" / "assets" / "a.js").write_text("js")
    (tmp_path / "dist-old").mkdir()
    (tmp_path / "dist-old" / "a.txt").write_text("밖")
    (tmp_path / "erp.db").write_text("밖")
    return tmp_path / "dist"


@pytest.mark.parametrize("path", ["index.html", "assets/a.js", "assets/../index.html"])
def test_files_inside_the_screen_folder_are_served(root, path):
    assert find_static_file(str(root), path)


@pytest.mark.parametrize("path", ["", "assets", "quotations", "../erp.db", "assets/../../erp.db", "../dist-old/a.txt", "{abs}", "a\0b"])
def test_nothing_outside_the_screen_folder_is_served(root, path):
    assert find_static_file(str(root), path.replace("{abs}", str(root.parent / "erp.db"))) is None
