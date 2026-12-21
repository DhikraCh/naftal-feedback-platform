"""API tests. SQLite by default; set TEST_DATABASE_URL to a PostgreSQL URL to run them there.

The data is the real pipeline output (pipeline_output_flat.json) when present, so the numbers
the dashboard shows are checked against the same file you imported.
"""
import json
import os
import pathlib
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select, text
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_db
from app.api.main import app
from app.db.admin_models import Admin
from app.db.models import Comment
from app.db.session import make_engine
from app.services.admin import create_admin
from app.services.ingest import ingest_prediction

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "pipeline_output_flat.json"
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)


@pytest.fixture()
def env(tmp_path):
    url = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tmp_path}/api.db"
    e = {**os.environ, "DATABASE_URL": url, "PYTHONPATH": str(ROOT)}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=e, check=True)
    engine = make_engine(url)
    if url.startswith("sqlite"):
        # the admin-layer migration uses now() as a column default; SQLite has no such function
        @event.listens_for(engine, "connect")
        def _now(dbapi_conn, _):
            dbapi_conn.create_function("now", 0, lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f"))

    Session = sessionmaker(bind=engine, expire_on_commit=False)

    with Session() as s, s.begin():
        records = json.loads(DATA.read_text(encoding="utf-8-sig")) if DATA.exists() else []
        for i, rec in enumerate(records):
            # give the first 40 a date (2 per day) so the time endpoints have something to group
            when = T0 + timedelta(hours=12 * i) if i < 40 else None
            ingest_prediction(s, rec, commented_at=when)
        admin = create_admin(s, "boss@naftal.dz", "Boss", "admin")
        reviewer = create_admin(s, "rev@naftal.dz", "Rev", "reviewer")
        ids = (admin.id, reviewer.id)

    def override():
        with Session() as s:
            yield s

    app.dependency_overrides[get_db] = override
    yield TestClient(app), Session, ids
    app.dependency_overrides.clear()
    engine.dispose()
    if os.getenv("TEST_DATABASE_URL"):
        subprocess.run([sys.executable, "-m", "alembic", "downgrade", "base"], cwd=ROOT, env=e, check=True)


pytestmark = pytest.mark.skipif(not DATA.exists(), reason="pipeline_output_flat.json not found")


def test_health(env):
    client, _, _ = env
    assert client.get("/api/health").json() == {"status": "ok"}


def test_overview_matches_database(env):
    client, Session, _ = env
    o = client.get("/api/overview").json()
    with Session() as s:
        assert o["total_comments"] == s.scalar(select(func.count()).select_from(Comment))
        assert o["needs_review"] == s.scalar(select(func.count()).select_from(Comment).where(Comment.review_status == "needs_review"))
        assert sum(o["sentiment"].values()) == o["total_comments"]  # every comment has exactly one overall sentiment
        assert o["undated_comments"] == s.scalar(select(func.count()).select_from(Comment).where(Comment.commented_at.is_(None)))
    assert o["retrain_threshold"] == 100 and o["pending_corrections"] == 0


def test_breakdown_overall_matches_view(env):
    client, Session, _ = env
    b = client.get("/api/sentiment-breakdown").json()
    with Session() as s:
        rows = dict(s.execute(text("SELECT overall_sentiment, COUNT(*) FROM comment_overall GROUP BY 1")).all())
    assert {k: b["overall"][k] for k in b["overall"] if b["overall"][k]} == rows
    assert b["model"]["mixed"] == 0  # the model never says "mixed"; it is derived


def test_aspect_sentiment_and_products(env):
    client, _, _ = env
    rows = client.get("/api/aspect-sentiment").json()
    assert rows and all(r["pos"] + r["neu"] + r["neg"] == r["total"] for r in rows)
    assert [r["total"] for r in rows] == sorted((r["total"] for r in rows), reverse=True)
    p = client.get("/api/products").json()
    assert p["items"] and all(i["pos"] + i["neu"] + i["neg"] + i["mixed"] == i["total"] for i in p["items"])
    total = client.get("/api/overview").json()["total_comments"]
    assert p["comments_without_product"] <= total


def test_comment_list_filters_and_pagination(env):
    client, _, _ = env
    page = client.get("/api/comments", params={"page_size": 10}).json()
    assert len(page["items"]) == 10 and page["pages"] == -(-page["total"] // 10)

    nr = client.get("/api/comments", params={"needs_review": True, "page_size": 100}).json()
    assert nr["total"] == client.get("/api/overview").json()["needs_review"]
    assert all(c["review_status"] == "needs_review" for c in nr["items"])

    mixed = client.get("/api/comments", params={"sentiment": "mixed", "page_size": 100}).json()
    for c in mixed["items"]:
        assert c["overall_sentiment"] == "mixed" and {"pos", "neg"} <= {a["sentiment"] for a in c["aspects"]}

    aspect = client.get("/api/aspect-sentiment").json()[0]["aspect"]
    by_aspect = client.get("/api/comments", params={"aspect": aspect, "page_size": 100}).json()
    assert by_aspect["total"] > 0 and all(aspect in [a["aspect"] for a in c["aspects"]] for c in by_aspect["items"])

    prod = client.get("/api/products").json()["items"][0]["name"]
    by_prod = client.get("/api/comments", params={"product": prod, "page_size": 100}).json()
    assert by_prod["total"] > 0 and all(prod in c["products"] for c in by_prod["items"])

    dated = client.get("/api/comments", params={"date_from": "2026-12-01", "date_to": "2026-12-03", "page_size": 100}).json()
    assert dated["total"] == 6 and all(c["commented_at"] for c in dated["items"])  # 2 per day, 3 days inclusive

    asc = client.get("/api/comments", params={"sort": "confidence_asc", "page_size": 100}).json()["items"]
    conf = [c["model_confidence"] for c in asc]
    assert conf == sorted(conf)

    assert client.get("/api/comments", params={"sentiment": "bogus"}).status_code == 422


def test_comment_detail_and_404(env):
    client, _, _ = env
    with_seg = next(c for c in client.get("/api/comments", params={"page_size": 100}).json()["items"] if c["aspects"])
    d = client.get(f"/api/comments/{with_seg['id']}").json()
    assert len(d["segments"]) == len(with_seg["aspects"]) and d["segments"][0]["corrections"] == []
    assert client.get("/api/comments/999999").status_code == 404


def test_timeline(env):
    client, _, _ = env
    day = client.get("/api/timeline").json()
    assert day["basis"] == "commented" and sum(p["total"] for p in day["points"]) == 40
    assert day["undated_comments"] == client.get("/api/overview").json()["total_comments"] - 40
    assert day["points"][0]["period"] == "2026-12-01" and day["points"][0]["total"] == 2
    week = client.get("/api/timeline", params={"granularity": "week"}).json()
    assert week["points"][0]["period"] == "2026-11-30"  # Monday of the week of 1 Dec 2026 (a Tuesday)
    month = client.get("/api/timeline", params={"granularity": "month"}).json()
    assert [p["period"] for p in month["points"]] == ["2026-12-01"] and month["points"][0]["total"] == 40
    ing = client.get("/api/timeline", params={"basis": "ingested"}).json()
    assert sum(p["total"] for p in ing["points"]) == client.get("/api/overview").json()["total_comments"]


def test_meta(env):
    client, _, _ = env
    m = client.get("/api/meta").json()
    assert m["aspects"] and m["products"] and m["sentiments"] == ["pos", "neu", "neg"]


def test_correction_flow_changes_data_only_after_approval(env):
    client, Session, (admin_id, reviewer_id) = env
    item = next(c for c in client.get("/api/comments", params={"needs_review": True, "page_size": 100}).json()["items"] if c["aspects"])
    seg = client.get(f"/api/comments/{item['id']}").json()["segments"][0]
    new = "pos" if seg["sentiment"] != "pos" else "neg"
    H = lambda i: {"X-Admin-Id": str(i)}  # noqa: E731

    assert client.post("/api/corrections", json={"segment_id": seg["id"], "field": "sentiment", "new_value": new}).status_code == 401
    r = client.post("/api/corrections", json={"segment_id": seg["id"], "field": "sentiment", "new_value": new, "reason": "test"}, headers=H(reviewer_id))
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert r.json()["old_value"] == seg["sentiment"] and r.json()["status"] == "pending"
    # still unchanged
    assert client.get(f"/api/comments/{item['id']}").json()["segments"][0]["sentiment"] == seg["sentiment"]
    assert client.get("/api/overview").json()["pending_corrections"] == 1
    # same field twice -> 409
    assert client.post("/api/corrections", json={"segment_id": seg["id"], "field": "sentiment", "new_value": new}, headers=H(reviewer_id)).status_code == 409
    # a reviewer cannot approve
    assert client.post(f"/api/corrections/{cid}/approve", headers=H(reviewer_id)).status_code == 403
    # an admin can
    a = client.post(f"/api/corrections/{cid}/approve", headers=H(admin_id))
    assert a.status_code == 200 and a.json()["status"] == "approved"
    d = client.get(f"/api/comments/{item['id']}").json()
    assert d["segments"][0]["sentiment"] == new and d["review_status"] == "corrected"
    assert d["segments"][0]["corrections"][0]["old_value"] == seg["sentiment"]
    assert client.post(f"/api/corrections/{cid}/approve", headers=H(admin_id)).status_code == 409  # already approved
    o = client.get("/api/overview").json()
    assert o["pending_corrections"] == 0 and o["approved_waiting_retraining"] == 1


def test_reject_and_validation(env):
    client, _, (admin_id, reviewer_id) = env
    item = next(c for c in client.get("/api/comments", params={"page_size": 100}).json()["items"] if c["aspects"])
    seg = client.get(f"/api/comments/{item['id']}").json()["segments"][0]
    H = lambda i: {"X-Admin-Id": str(i)}  # noqa: E731
    assert client.post("/api/corrections", json={"segment_id": seg["id"], "field": "sentiment", "new_value": "great"}, headers=H(reviewer_id)).status_code == 409
    assert client.post("/api/corrections", json={"segment_id": seg["id"], "field": "sentiment", "new_value": seg["sentiment"]}, headers=H(reviewer_id)).status_code == 409
    assert client.post("/api/corrections", json={"segment_id": 99999, "field": "sentiment", "new_value": "pos"}, headers=H(reviewer_id)).status_code == 404
    new = "pos" if seg["sentiment"] != "pos" else "neg"
    cid = client.post("/api/corrections", json={"segment_id": seg["id"], "field": "sentiment", "new_value": new}, headers=H(reviewer_id)).json()["id"]
    r = client.post(f"/api/corrections/{cid}/reject", json={"reject_reason": "model was right"}, headers=H(admin_id))
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["reject_reason"] == "model was right"
    assert client.get("/api/corrections", params={"status": "rejected"}).json()["total"] == 1
    assert client.get("/api/corrections", params={"status": "pending"}).json()["total"] == 0
    assert [a["role"] for a in client.get("/api/admins").json()] == ["admin", "reviewer"]