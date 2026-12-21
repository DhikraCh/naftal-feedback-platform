"""API tests for: whole-comment corrections, "model was right", audit sample, issues, alerts.

Runs on SQLite by default. To run on PostgreSQL too:
    TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/absa_test pytest tests/test_review_issues_alerts.py
(use an EMPTY test database: the tables are dropped and recreated).
"""
import importlib.util
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.admin_models  # noqa: F401  (registers the admin tables)
from app.api.deps import get_db
from app.api.main import app
from app.db.admin_models import Admin
from app.db.models import Aspect, Base, Product
from app.services import admin as svc
from app.services.ingest import ingest_prediction

# the comment_overall view comes from the migration, so the test uses the very same SQL
_spec = importlib.util.spec_from_file_location(
    "m0003", Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0003_comment_level_review.py"
)
_m = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_m)

TEST_URL = os.getenv("TEST_DATABASE_URL", "sqlite://")


@pytest.fixture()
def db_factory():
    if TEST_URL.startswith("sqlite"):
        engine = create_engine(TEST_URL, poolclass=StaticPool, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _fk(conn, _):
            conn.execute("PRAGMA foreign_keys=ON")
    else:
        engine = create_engine(TEST_URL)
    with engine.begin() as c:
        c.execute(text("DROP VIEW IF EXISTS comment_overall"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with engine.begin() as c:
        c.execute(text(_m.VIEW_NEW))
    yield sessionmaker(bind=engine, expire_on_commit=False)
    with engine.begin() as c:
        c.execute(text("DROP VIEW IF EXISTS comment_overall"))
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture()
def world(db_factory):
    """Three admins, two products, a few comments (some with segments, some without)."""
    with db_factory() as s:
        admin = svc.create_admin(s, "admin@x.dz", "Ada Admin", "admin")
        reviewer = svc.create_admin(s, "rev@x.dz", "Rev Iewer", "reviewer")
        handler = svc.create_admin(s, "hand@x.dz", "Han Dler", "handler")
        c_mixed, _ = ingest_prediction(s, {
            "comment": "prix ghali mais service mli7", "model_sentiment": "neg", "confidence": 0.5,
            "segments": [
                {"aspect": "price", "text": "prix ghali", "sentiment": "neg", "confidence": 0.9},
                {"aspect": "service", "text": "service mli7", "sentiment": "pos", "confidence": 0.8},
            ],
            "products": ["Diesel"], "needs_review": True, "review_reasons": ["low_confidence"],
        })
        c_empty, _ = ingest_prediction(s, {
            "comment": "merci", "model_sentiment": "neu", "confidence": 0.4,
            "segments": [], "products": [], "needs_review": True, "review_reasons": ["no_aspect"],
        })
        c_empty2, _ = ingest_prediction(s, {
            "comment": "hello", "model_sentiment": "pos", "confidence": 0.45,
            "segments": [], "products": [], "needs_review": True, "review_reasons": ["no_aspect"],
        })
        sure = []
        for i in range(6):
            c, _ = ingest_prediction(s, {
                "comment": f"sure comment {i}", "model_sentiment": "pos", "confidence": 0.99,
                "segments": [{"aspect": "quality", "text": "x", "sentiment": "pos", "confidence": 0.9}],
                "products": ["Diesel"], "needs_review": False,
            })
            sure.append(c.id)
        for name in ("availability",):
            s.add(Aspect(name=name))
        s.add(Product(name="B13"))
        s.commit()
        ids = dict(
            admin=admin.id, reviewer=reviewer.id, handler=handler.id,
            mixed=c_mixed.id, empty=c_empty.id, empty2=c_empty2.id, sure=sure,
        )
        ids["price_seg"] = c_mixed.segments[0].id
        ids["diesel"] = s.query(Product).filter_by(name="Diesel").one().id
        ids["price"] = s.query(Aspect).filter_by(name="price").one().id
    return ids


@pytest.fixture()
def api(db_factory):
    def _db():
        with db_factory() as s:
            yield s

    app.dependency_overrides[get_db] = _db
    yield TestClient(app)
    app.dependency_overrides.clear()


def as_(who):
    return {"X-Admin-Id": str(who)}


# --------------------------------------------------------------------- model was right
def test_confirm_takes_comment_out_of_the_queue(api, world):
    r = api.post(f"/api/comments/{world['empty']}/confirm", headers=as_(world["reviewer"]))
    assert r.status_code == 200 and r.json()["review_status"] == "confirmed"
    detail = api.get(f"/api/comments/{world['empty']}").json()
    assert detail["confirmed_by_name"] == "Rev Iewer" and detail["confirmed_at"]
    queue = api.get("/api/comments", params={"needs_review": True}).json()
    assert world["empty"] not in [c["id"] for c in queue["items"]]
    assert api.get("/api/overview").json()["confirmed"] == 1


def test_confirm_rules(api, world):
    url = f"/api/comments/{world['empty']}/confirm"
    assert api.post(url).status_code == 401  # nobody chosen
    assert api.post(url, headers=as_(world["handler"])).status_code == 403  # handlers do not review
    assert api.post(f"/api/comments/{world['sure'][0]}/confirm", headers=as_(world["admin"])).status_code == 409  # not in queue
    assert api.post("/api/comments/99999/confirm", headers=as_(world["admin"])).status_code == 404
    assert api.post(url, headers=as_(world["admin"])).status_code == 200
    assert api.post(url, headers=as_(world["admin"])).status_code == 409  # already confirmed


def test_cannot_confirm_while_a_correction_is_pending(api, world):
    body = {"comment_id": world["empty"], "field": "comment_sentiment", "new_value": "pos"}
    assert api.post("/api/corrections", json=body, headers=as_(world["reviewer"])).status_code == 201
    r = api.post(f"/api/comments/{world['empty']}/confirm", headers=as_(world["reviewer"]))
    assert r.status_code == 409 and "pending" in r.json()["detail"]


# ------------------------------------------------------- correction on the whole comment
def test_comment_sentiment_correction_flow(api, world):
    cid = world["empty"]
    body = {"comment_id": cid, "field": "comment_sentiment", "new_value": "pos", "reason": "it is thanks"}
    r = api.post("/api/corrections", json=body, headers=as_(world["reviewer"]))
    assert r.status_code == 201
    c = r.json()
    assert c["segment_id"] is None and c["comment_id"] == cid and c["old_value"] == "neu" and c["segment_text"] is None
    # same proposal twice -> refused
    assert api.post("/api/corrections", json=body, headers=as_(world["reviewer"])).status_code == 409
    # a reviewer cannot approve
    assert api.post(f"/api/corrections/{c['id']}/approve", headers=as_(world["reviewer"])).status_code == 403
    ok = api.post(f"/api/corrections/{c['id']}/approve", headers=as_(world["admin"]))
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    d = api.get(f"/api/comments/{cid}").json()
    assert d["overall_sentiment"] == "pos"  # the view now uses the human fix
    assert d["model_sentiment"] == "neu"  # the model's own answer is untouched
    assert d["review_status"] == "corrected"
    assert [x["id"] for x in d["comment_corrections"]] == [c["id"]]
    # it also shows up in the corrections list, with the comment text instead of a segment
    listed = api.get("/api/corrections", params={"status": "approved"}).json()["items"]
    assert listed[0]["comment_text"] == "merci" and listed[0]["segment_text"] is None


def test_comment_sentiment_rules(api, world):
    h = as_(world["reviewer"])
    on_segmented = {"comment_id": world["mixed"], "field": "comment_sentiment", "new_value": "pos"}
    assert api.post("/api/corrections", json=on_segmented, headers=h).status_code == 409
    same = {"comment_id": world["empty"], "field": "comment_sentiment", "new_value": "neu"}
    assert api.post("/api/corrections", json=same, headers=h).status_code == 409
    bad = {"comment_id": world["empty"], "field": "comment_sentiment", "new_value": "great"}
    assert api.post("/api/corrections", json=bad, headers=h).status_code == 409
    assert api.post("/api/corrections", json={"field": "comment_sentiment", "new_value": "pos"}, headers=h).status_code == 422
    missing = {"comment_id": 99999, "field": "comment_sentiment", "new_value": "pos"}
    assert api.post("/api/corrections", json=missing, headers=h).status_code == 404


def test_add_aspect_creates_the_missing_segment(api, world):
    cid, h = world["empty2"], as_(world["reviewer"])
    body = {"comment_id": cid, "field": "add_aspect", "new_value": "availability", "new_sentiment": "neg"}
    r = api.post("/api/corrections", json=body, headers=h)
    assert r.status_code == 201 and r.json()["new_sentiment"] == "neg" and r.json()["old_value"] == ""
    assert api.post("/api/corrections", json=body, headers=h).status_code == 409  # already pending
    api.post(f"/api/corrections/{r.json()['id']}/approve", headers=as_(world["admin"]))
    d = api.get(f"/api/comments/{cid}").json()
    assert [(g["aspect"], g["sentiment"], g["text"]) for g in d["segments"]] == [("availability", "neg", "hello")]
    assert d["overall_sentiment"] == "neg" and d["review_status"] == "corrected"
    # the aspect is there now, so adding it again is refused
    assert api.post("/api/corrections", json=body, headers=h).status_code == 409


def test_add_aspect_rules(api, world):
    h = as_(world["reviewer"])
    base = {"comment_id": world["empty"], "field": "add_aspect", "new_value": "availability", "new_sentiment": "neg"}
    assert api.post("/api/corrections", json={**base, "new_sentiment": None}, headers=h).status_code == 422
    assert api.post("/api/corrections", json={**base, "new_value": "no-such-aspect"}, headers=h).status_code == 409
    # an aspect the comment already has
    dup = {**base, "comment_id": world["mixed"], "new_value": "price"}
    assert api.post("/api/corrections", json=dup, headers=h).status_code == 409
    # a comment that already has segments can still get a NEW aspect
    extra = {**base, "comment_id": world["mixed"]}
    assert api.post("/api/corrections", json=extra, headers=h).status_code == 201


def test_segment_corrections_still_work(api, world):
    body = {"segment_id": world["price_seg"], "field": "sentiment", "new_value": "neu"}
    r = api.post("/api/corrections", json=body, headers=as_(world["reviewer"]))
    assert r.status_code == 201 and r.json()["comment_id"] == world["mixed"] and r.json()["segment_text"] == "prix ghali"
    api.post(f"/api/corrections/{r.json()['id']}/approve", headers=as_(world["admin"]))
    d = api.get(f"/api/comments/{world['mixed']}").json()
    assert d["segments"][0]["sentiment"] == "neu" and d["segments"][0]["corrections"][0]["status"] == "approved"
    assert d["comment_corrections"] == []


# ------------------------------------------------------------------------- audit sample
def test_audit_sample_and_summary(api, world):
    assert api.post("/api/review/audit-sample", json={"n": 3}, headers=as_(world["reviewer"])).status_code == 403
    assert api.post("/api/review/audit-sample", json={"n": 0}, headers=as_(world["admin"])).status_code == 422
    r = api.post("/api/review/audit-sample", json={"n": 4}, headers=as_(world["admin"]))
    assert r.json() == {"pulled_in": 4}
    queue = api.get("/api/comments", params={"needs_review": True, "page_size": 100}).json()
    sampled = [c for c in queue["items"] if "audit_sample" in c["review_reasons"]]
    assert len(sampled) == 4 and all(c["id"] in world["sure"] for c in sampled)
    # asking for more than exist only takes what is left (2 auto-accepted comments remain)
    assert api.post("/api/review/audit-sample", json={"n": 50}, headers=as_(world["admin"])).json() == {"pulled_in": 2}
    assert api.post("/api/review/audit-sample", json={"n": 5}, headers=as_(world["admin"])).json() == {"pulled_in": 0}

    summary = api.get("/api/review/audit-summary").json()
    assert summary == {"sampled": 6, "waiting": 6, "confirmed": 0, "corrected": 0, "agreement": None}
    # 2 confirmed, 1 corrected -> agreement 2/3
    a, b, c = (x["id"] for x in sampled[:3])
    for cid in (a, b):
        assert api.post(f"/api/comments/{cid}/confirm", headers=as_(world["reviewer"])).status_code == 200
    seg = api.get(f"/api/comments/{c}").json()["segments"][0]
    fix = api.post("/api/corrections", json={"segment_id": seg["id"], "field": "sentiment", "new_value": "neg"},
                   headers=as_(world["reviewer"])).json()
    api.post(f"/api/corrections/{fix['id']}/approve", headers=as_(world["admin"]))
    summary = api.get("/api/review/audit-summary").json()
    assert (summary["waiting"], summary["confirmed"], summary["corrected"], summary["agreement"]) == (3, 2, 1, 0.6667)


# --------------------------------------------------------------------------------- issues
def new_issue(api, world, **extra):
    body = {"title": "Diesel price complaints", "product_id": world["diesel"], "aspect_id": world["price"], **extra}
    return api.post("/api/issues", json=body, headers=as_(world["handler"]))


def test_issue_lifecycle(api, world):
    r = new_issue(api, world, description="many people say it is expensive", comment_ids=[world["mixed"]],
                  assigned_to=world["handler"])
    assert r.status_code == 201
    issue = r.json()
    assert issue["status"] == "new" and issue["comment_count"] == 1 and issue["assigned_to_name"] == "Han Dler"
    assert issue["allowed_next"] == ["under_investigation"]
    assert [c["id"] for c in issue["comments"]] == [world["mixed"]]
    assert [h["to_status"] for h in issue["history"]] == ["new"]

    url = f"/api/issues/{issue['id']}"
    h = as_(world["handler"])
    # you cannot jump to resolved
    assert api.post(f"{url}/status", json={"to_status": "resolved"}, headers=h).status_code == 409
    for step in ("under_investigation", "action_taken", "resolved"):
        r = api.post(f"{url}/status", json={"to_status": step, "note": f"-> {step}"}, headers=h)
        assert r.status_code == 200 and r.json()["status"] == step
    done = r.json()
    assert done["resolved_at"] and done["allowed_next"] == ["under_investigation"]
    assert [x["to_status"] for x in done["history"]] == ["new", "under_investigation", "action_taken", "resolved"]
    assert done["history"][-1]["changed_by_name"] == "Han Dler" and done["history"][-1]["note"] == "-> resolved"
    # reopening clears resolved_at
    reopened = api.post(f"{url}/status", json={"to_status": "under_investigation"}, headers=h).json()
    assert reopened["resolved_at"] is None
    assert api.get("/api/overview").json()["open_issues"] == 1


def test_issue_comments_owner_and_edit(api, world):
    issue = new_issue(api, world).json()
    url, h = f"/api/issues/{issue['id']}", as_(world["handler"])
    r = api.post(f"{url}/comments", json={"comment_ids": [world["mixed"], world["sure"][0]]}, headers=h)
    assert r.status_code == 200 and r.json()["comment_count"] == 2
    # adding the same comment again changes nothing
    assert api.post(f"{url}/comments", json={"comment_ids": [world["mixed"]]}, headers=h).json()["comment_count"] == 2
    assert api.post(f"{url}/comments", json={"comment_ids": [99999]}, headers=h).status_code == 404
    assert api.delete(f"{url}/comments/{world['sure'][0]}", headers=h).json()["comment_count"] == 1
    assert api.delete(f"{url}/comments/{world['sure'][0]}", headers=h).status_code == 404

    r = api.patch(url, json={"assigned_to": world["admin"], "title": "Renamed"}, headers=h).json()
    assert r["assigned_to_name"] == "Ada Admin" and r["title"] == "Renamed"
    assert api.patch(url, json={"assigned_to": None}, headers=h).json()["assigned_to"] is None  # unassign
    # a field that is not sent stays as it was
    assert api.patch(url, json={"description": "d"}, headers=h).json()["title"] == "Renamed"
    # reviewers cannot be owners
    assert api.patch(url, json={"assigned_to": world["reviewer"]}, headers=h).status_code == 403


def test_issue_rules_and_lists(api, world):
    assert api.post("/api/issues", json={"title": "x", "product_id": world["diesel"], "aspect_id": world["price"]},
                    headers=as_(world["reviewer"])).status_code == 403
    assert new_issue(api, world, comment_ids=[424242]).status_code == 404
    bad_product = api.post("/api/issues", json={"title": "x", "product_id": 9999, "aspect_id": world["price"]},
                           headers=as_(world["handler"]))
    assert bad_product.status_code == 404
    assert api.get("/api/issues/9999").status_code == 404
    first = new_issue(api, world).json()
    second = new_issue(api, world, title="Other", assigned_to=world["admin"]).json()
    api.post(f"/api/issues/{first['id']}/status", json={"to_status": "under_investigation"}, headers=as_(world["handler"]))
    assert api.get("/api/issues").json()["total"] == 2
    assert [i["id"] for i in api.get("/api/issues", params={"status": "new"}).json()["items"]] == [second["id"]]
    assert [i["id"] for i in api.get("/api/issues", params={"assigned_to": world["admin"]}).json()["items"]] == [second["id"]]
    assert api.get("/api/issues", params={"status": "bogus"}).status_code == 422


def test_issue_candidates_are_negative_complaints_not_yet_linked(api, world):
    q = {"product_id": world["diesel"], "aspect_id": world["price"]}
    ids = [c["id"] for c in api.get("/api/issue-candidates", params=q).json()]
    assert ids == [world["mixed"]]  # only the Diesel comment with a NEGATIVE price segment
    issue = new_issue(api, world, comment_ids=[world["mixed"]]).json()
    assert api.get("/api/issue-candidates", params={**q, "issue_id": issue["id"]}).json() == []


# --------------------------------------------------------------------------------- alerts
@pytest.fixture()
def alerts(db_factory, world):
    with db_factory() as s:
        svc.raise_alert(s, "trend_spike", "Diesel price complaints up", severity="medium",
                        product_id=world["diesel"], aspect_id=world["price"])
        svc.raise_alert(s, "critical_incident", "Gas smell reported", severity="critical", comment_id=world["empty"],
                        message="safety")
        svc.raise_alert(s, "recurring_complaint", "B13 availability", severity="high", product_id=world["diesel"])
        s.commit()


def test_alerts_list_most_severe_open_first(api, world, alerts):
    page = api.get("/api/alerts").json()
    assert page["total"] == 3
    assert [a["severity"] for a in page["items"]] == ["critical", "high", "medium"]
    crit = page["items"][0]
    assert crit["type"] == "critical_incident" and crit["comment_text"] == "merci" and crit["status"] == "open"
    assert api.get("/api/alerts", params={"severity": "high"}).json()["total"] == 1
    assert api.get("/api/alerts", params={"type": "trend_spike"}).json()["items"][0]["product"] == "Diesel"
    assert api.get("/api/alerts", params={"status": "bogus"}).status_code == 422
    assert api.get("/api/overview").json()["open_alerts"] == 3


def test_acknowledge_and_dismiss(api, world, alerts):
    items = api.get("/api/alerts").json()["items"]
    crit, high, medium = items
    h = as_(world["handler"])
    issue = new_issue(api, world).json()

    r = api.post(f"/api/alerts/{crit['id']}/acknowledge", json={"issue_id": issue["id"]}, headers=h)
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["issue_title"], r.json()["handled_by_name"]) == ("acknowledged", "Diesel price complaints", "Han Dler")
    # acknowledging with no body is fine too
    assert api.post(f"/api/alerts/{high['id']}/acknowledge", headers=h).json()["status"] == "acknowledged"
    d = api.post(f"/api/alerts/{medium['id']}/dismiss", json={"reason": "duplicate"}, headers=h)
    assert d.json()["status"] == "dismissed" and d.json()["dismiss_reason"] == "duplicate"

    assert api.post(f"/api/alerts/{crit['id']}/dismiss", headers=h).status_code == 409  # already handled
    assert api.post("/api/alerts/9999/acknowledge", headers=h).status_code == 404
    assert api.post(f"/api/alerts/{crit['id']}/acknowledge", headers=as_(world["reviewer"])).status_code == 403
    # handled alerts sort after open ones
    assert api.get("/api/overview").json()["open_alerts"] == 0


def test_acknowledge_with_unknown_issue_is_rejected_and_alert_stays_open(api, world, alerts):
    alert = api.get("/api/alerts", params={"status": "open"}).json()["items"][0]
    r = api.post(f"/api/alerts/{alert['id']}/acknowledge", json={"issue_id": 9999}, headers=as_(world["handler"]))
    assert r.status_code == 404
    assert api.get("/api/alerts", params={"status": "open"}).json()["total"] == 3