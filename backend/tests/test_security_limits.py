"""Use normal fixtures and small test limits to exercise security boundaries."""

from dataclasses import replace
from io import BytesIO
import json

import fitz
import pytest
from PIL import Image

from app import request_limits
from app.api import academic_calendar, materials
from app.config import settings
from app.services import file_parser, llm_provider
from app.services.material_worker import run_worker


def test_hosted_calendar_rejects_credentials_even_with_local_flag(client, monkeypatch):
    monkeypatch.setattr(academic_calendar, "settings", replace(settings, app_env="production", local_njust_enabled=True))
    assert not client.get("/api/academic-calendar/overview").json()["njust_credentials_enabled"]
    prefix = "/api/academic-calendar/integrations/njust"
    assert client.post(f"{prefix}/captcha").status_code == 404
    assert client.delete(f"{prefix}/session/unused").status_code == 404
    payload = dict(session_id="a" * 43, username="student", password="local-test", captcha="1234",
                   term="2026-2027-1", semester_start="2026-09-07", semester_weeks=18,
                   acknowledge_insecure_transport=True)
    response = client.post(f"{prefix}/preview", json=payload)
    assert response.status_code == 404 and response.json()["error"]["code"] == "NJUST_DISABLED"


def test_pdf_checks_entire_pixel_budget_before_rendering(monkeypatch):
    with fitz.open() as doc:
        doc.new_page(width=20, height=20)
        doc.new_page(width=20, height=20)
        content = doc.tobytes()
    monkeypatch.setattr(file_parser, "MAX_PDF_OCR_PIXELS", 2000)
    monkeypatch.setattr(fitz.Page, "get_pixmap", lambda *a, **kw: pytest.fail("rendered before validation"))
    with pytest.raises(file_parser.FileProcessingError) as error:
        file_parser.extract_text("pdf", content)
    assert error.value.code == "PDF_PIXEL_LIMIT"


def test_image_decoder_matches_extension():
    buffer = BytesIO()
    Image.new("RGB", (2, 2)).save(buffer, "BMP")
    file_parser.prepare_upload("example.bmp", "image/bmp", buffer.getvalue())
    with pytest.raises(file_parser.FileProcessingError):
        file_parser.prepare_upload("example.png", "image/png", buffer.getvalue())


def test_long_notice_keeps_body_and_manual_extraction_respects_limit(client, isolated_upload_dir):
    original = "课程阅读材料。" * 10_000
    response = client.post("/api/materials/upload",
                           files={"files": ("reading.txt", original.encode(), "text/plain")})
    assert response.status_code == 201
    item = response.json()[0]
    assert item["extracted_text"] == original and item["processing_status"] == "processed"
    assert item["extraction_status"] == "failed"
    retried = client.post(f"/api/materials/{item['id']}/extract")
    assert retried.status_code == 422 and retried.json()["error"]["code"] == "EXTRACTION_TEXT_LIMIT"
    assert (isolated_upload_dir / item["stored_path"]).read_text(encoding="utf-8") == original


def test_csv_text_is_exported_as_literal(client):
    import csv
    from io import StringIO

    task = client.post("/api/tasks", json={"name": "=course-average", "description": "普通备注"})
    assert task.status_code == 201
    response = client.get("/api/exports/tasks.csv")
    row = list(csv.reader(StringIO(response.content.decode("utf-8-sig"))))[1]
    assert row[0] == "'=course-average" and row[-1] == "普通备注"


def test_clause_scanner_visits_each_character_once(monkeypatch):
    text = "课堂通知，阅读讲义，明天提交作业，后天参加考试。"
    pattern = llm_provider._ACTION_WORD_PATTERN
    visited = []

    class RecordingPattern:
        def search(self, clause):
            visited.append(len(clause))
            return pattern.search(clause)

    monkeypatch.setattr(llm_provider, "_ACTION_WORD_PATTERN", RecordingPattern())
    parts = llm_provider._split_comma_task_boundaries(llm_provider.SourcePart(text, 0, len(text)))
    assert sum(visited) <= len(text)
    assert [text[p.start:p.end] for p in parts] == ["课堂通知，阅读讲义，明天提交作业", "后天参加考试。"]


def test_worker_parses_and_extracts_regular_notice():
    text = "请于周五提交作业。"
    assert run_worker("parse", "txt", text.encode()) == text
    payload = dict(extracted_text=text, original_filename="作业.txt", source_time="2026-11-23T00:00:00+00:00")
    result = run_worker("rules", "text", json.dumps(payload).encode())
    assert result["tasks"][0]["source_quote"] in text


def test_material_list_detail_quota_and_file_cleanup(client, monkeypatch, isolated_upload_dir):
    course = client.post("/api/courses", json={"name": "语文"}).json()
    response = client.post("/api/materials/upload", data={"course_id": course["id"]},
                           files={"files": ("note.txt", "阅读讲义".encode(), "text/plain")})
    assert response.status_code == 201
    item = response.json()[0]
    row = client.get("/api/materials", params={"q": "讲义"}).json()[0]
    assert row["has_extracted_text"] and row["matched_fields"] == ["content"]
    assert "extracted_text" not in row and "extraction_result" not in row
    assert client.get(f"/api/materials/{item['id']}").json()["extracted_text"] == "阅读讲义"
    assert "extracted_text" not in client.get("/api/dashboard").json()["recent_materials"][0]
    monkeypatch.setattr(materials, "settings", replace(materials.settings, material_quota_mb=0))
    denied = client.post("/api/materials/upload", files={"files": ("extra.txt", b"notes", "text/plain")})
    assert denied.status_code == 413 and denied.json()["error"]["code"] == "MATERIAL_QUOTA"
    assert [p for p in isolated_upload_dir.rglob("*") if p.is_file()] == [isolated_upload_dir / item["stored_path"]]
    assert client.delete(f"/api/courses/{course['id']}").status_code == 204
    assert not (isolated_upload_dir / item["stored_path"]).exists()


def test_streamed_body_limit(monkeypatch):
    monkeypatch.setattr(request_limits, "JSON_BODY_LIMIT", 4)
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.add_middleware(request_limits.RequestBodyLimit)

    @app.post("/")
    async def echo(request: Request):
        return len(await request.body())

    with TestClient(app) as client:
        assert client.post("/", content=iter([b"12", b"34"])).json() == 4
        assert client.post("/", content=iter([b"123", b"45"])).status_code == 413
        assert client.post("/", content=b"12345").status_code == 413


def test_concurrent_writers_cannot_exceed_material_budget(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from fastapi import HTTPException
    from sqlalchemy import create_engine, func, select
    from sqlalchemy.orm import Session
    from app.database import Base
    from app.models.material import Material

    engine = create_engine(f"sqlite:///{(tmp_path / 'workspace.db').as_posix()}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(materials, "settings", replace(settings, material_quota_mb=1))
    ready = Barrier(2)

    def write(index):
        with Session(engine) as db:
            db.add(Material(original_filename=f"note-{index}", file_size=600_000))
            ready.wait(timeout=5)
            try:
                materials._commit_materials_with_quota(db)
            except HTTPException as exc:
                return exc.status_code
            return 201

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(write, range(2))) == [201, 413]
        with Session(engine) as db:
            assert db.scalar(select(func.count(Material.id))) == 1
    finally:
        engine.dispose()


def test_quota_reservation_rolls_back_if_global_budget_is_full(tmp_path):
    from fastapi import HTTPException
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session
    from app.models.user import RequestBudget
    from app.services.request_budget import reserve_requests

    engine = create_engine(f"sqlite:///{(tmp_path / 'auth.db').as_posix()}")
    RequestBudget.__table__.create(engine)
    try:
        with Session(engine) as db:
            reserve_requests(db, [("test-global", 1)], 86400)
            with pytest.raises(HTTPException) as error:
                reserve_requests(db, [("test-user", 2), ("test-global", 1)], 86400)
            assert error.value.status_code == 429
            assert int(error.value.headers["Retry-After"]) > 0
            assert db.scalars(select(RequestBudget.used)).all() == [1]
    finally:
        engine.dispose()
