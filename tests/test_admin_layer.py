"""Tests for the admin layer (corrections, issues, alerts).

Run on SQLite (default) or PostgreSQL:
    TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost/naftal_test pytest tests/test_admin_layer.py

The fixtures at the top (engine, session, world) are self-contained. `world` builds
starter rows with the columns of a minimal schema: adapt Comment/Segment/Aspect/Product
construction to your real models' required columns (e.g. the comment hash).
"""
import itertools
import os
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

import app.db.admin_models  # noqa: F401  (registers the admin tables)
from app.db.models import Aspect, Base, Comment, Product, Segment

DB_URL = os.environ.get("TEST_DATABASE_URL", "sqlite://")


_counter = itertools.count(1)


def make(model, **values):
    """Build a model row, auto-filling any required column you did not give.

    Your real tables may have extra NOT NULL columns (dedup_hash, confidence...).
    Columns that are required, have no default and are not foreign keys get a dummy
    value, so these tests keep working when you add columns later.
    """
    for col in model.__table__.columns:
        if col.name in values or col.primary_key or col.nullable or col.foreign_keys:
            continue
        if col.default is not None or col.server_default is not None:
            continue
        try:
            py = col.type.python_type
        except NotImplementedError:
            py = str
        n = next(_counter)
        if py is str:
            values[col.name] = f"test-{col.name}-{n}"
        elif py is bool:
            values[col.name] = False
        elif py is int:
            values[col.name] = 1
        elif py is float:
            values[col.name] = 0.9
        elif py is datetime:
            values[col.name] = datetime.now(timezone.utc)
    return model(**values)


@pytest.fixture(scope="session")
def engine():
    """SQLite in memory by default. On PostgreSQL the tables live in a throw-away schema,
    so they never collide with the tables that test_core.py creates through Alembic."""
    if not DB_URL.startswith("postgresql"):
        eng = create_engine(DB_URL)
        Base.metadata.create_all(eng)
        yield eng
        return

    schema = f"admin_test_{uuid.uuid4().hex[:8]}"
    admin_eng = create_engine(DB_URL, isolation_level="AUTOCOMMIT")
    with admin_eng.connect() as c:
        c.execute(text(f'CREATE SCHEMA "{schema}"'))
    eng = create_engine(DB_URL, connect_args={"options": f"-csearch_path={schema}"})
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()
    with admin_eng.connect() as c:
        c.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    admin_eng.dispose()


@pytest.fixture()
def session(engine):
    """Each test runs in a transaction that is rolled back afterwards."""
    conn = engine.connect()
    trans = conn.begin()
    s = Session(conn, join_transaction_mode="create_savepoint")
    yield s
    s.close()
    trans.rollback()
    conn.close()


@pytest.fixture()
def world(session):
    """Starter data: aspects, a product, one comment with two segments, three admins."""
    from app.services.admin import create_admin

    price, service = make(Aspect, name="price"), make(Aspect, name="service")
    b13 = make(Product, name="B13")
    comment = make(Comment, text="prix ghali bzaf mais service mli7", model_sentiment="neg",
                   review_status="needs_review")
    session.add_all([price, service, b13, comment])
    session.flush()
    seg_price = make(Segment, comment_id=comment.id, aspect_id=price.id, text="prix ghali bzaf", sentiment="neg")
    seg_service = make(Segment, comment_id=comment.id, aspect_id=service.id, text="service mli7", sentiment="pos")
    session.add_all([seg_price, seg_service])
    session.flush()
    boss = create_admin(session, "Boss@naftal.dz", "Boss", "admin")
    reviewer = create_admin(session, "rev@naftal.dz", "Reviewer", "reviewer")
    handler = create_admin(session, "hand@naftal.dz", "Handler", "handler")
    return dict(price=price, service=service, b13=b13, comment=comment, seg_price=seg_price,
                seg_service=seg_service, boss=boss, reviewer=reviewer, handler=handler)


import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.admin_models import Alert, Correction
from app.services import admin as svc
from app.services.admin import WorkflowError


# ------------------------------------------------------------------ admins
def test_admin_email_unique_case_insensitive(session, world):
    with pytest.raises(IntegrityError):
        svc.create_admin(session, "BOSS@naftal.dz", "Dup", "admin")


def test_admin_role_check(session):
    with pytest.raises(IntegrityError):
        svc.create_admin(session, "x@naftal.dz", "X", "superuser")


# ------------------------------------------------------------- corrections
def test_correction_keeps_old_and_new_and_applies_on_approval(session, world):
    c = svc.propose_correction(session, world["seg_price"].id, "sentiment", "neu",
                               world["reviewer"].id, reason="just a statement")
    assert (c.old_value, c.new_value, c.status) == ("neg", "neu", "pending")
    assert world["seg_price"].sentiment == "neg"  # untouched until approved

    svc.approve_correction(session, c.id, world["boss"].id)
    assert c.status == "approved" and c.reviewed_by == world["boss"].id
    assert world["seg_price"].sentiment == "neu"
    assert (c.old_value, c.new_value) == ("neg", "neu")  # history kept
    assert world["comment"].review_status == "corrected"


def test_aspect_correction(session, world):
    c = svc.propose_correction(session, world["seg_price"].id, "aspect", "service", world["reviewer"].id)
    assert c.old_value == "price"
    svc.approve_correction(session, c.id, world["boss"].id)
    assert world["seg_price"].aspect_id == world["service"].id


def test_unknown_aspect_rejected(session, world):
    with pytest.raises(WorkflowError):
        svc.propose_correction(session, world["seg_price"].id, "aspect", "nonsense", world["reviewer"].id)


def test_invalid_sentiment_value_rejected(session, world):
    with pytest.raises(WorkflowError):
        svc.propose_correction(session, world["seg_price"].id, "sentiment", "negative", world["reviewer"].id)


def test_same_value_rejected(session, world):
    with pytest.raises(WorkflowError):
        svc.propose_correction(session, world["seg_price"].id, "sentiment", "neg", world["reviewer"].id)


def test_only_one_pending_per_segment_field(session, world):
    svc.propose_correction(session, world["seg_price"].id, "sentiment", "neu", world["reviewer"].id)
    with pytest.raises(IntegrityError):
        svc.propose_correction(session, world["seg_price"].id, "sentiment", "pos", world["reviewer"].id)


def test_reviewer_cannot_approve(session, world):
    c = svc.propose_correction(session, world["seg_price"].id, "sentiment", "neu", world["reviewer"].id)
    with pytest.raises(WorkflowError):
        svc.approve_correction(session, c.id, world["reviewer"].id)


def test_cannot_review_twice(session, world):
    c = svc.propose_correction(session, world["seg_price"].id, "sentiment", "neu", world["reviewer"].id)
    svc.reject_correction(session, c.id, world["boss"].id, "wrong")
    assert c.status == "rejected" and world["seg_price"].sentiment == "neg"
    with pytest.raises(WorkflowError):
        svc.approve_correction(session, c.id, world["boss"].id)


def test_rejected_then_new_proposal_allowed(session, world):
    c = svc.propose_correction(session, world["seg_price"].id, "sentiment", "neu", world["reviewer"].id)
    svc.reject_correction(session, c.id, world["boss"].id)
    svc.propose_correction(session, world["seg_price"].id, "sentiment", "pos", world["reviewer"].id)


def test_stale_correction_cannot_be_approved(session, world):
    c = svc.propose_correction(session, world["seg_price"].id, "sentiment", "neu", world["reviewer"].id)
    world["seg_price"].sentiment = "pos"
    session.flush()
    with pytest.raises(WorkflowError):
        svc.approve_correction(session, c.id, world["boss"].id)


def test_db_blocks_inconsistent_review_fields(session, world):
    c = svc.propose_correction(session, world["seg_price"].id, "sentiment", "neu", world["reviewer"].id)
    c.status = "approved"  # no reviewer / time
    with pytest.raises(IntegrityError):
        session.flush()


def test_retraining_counter_and_batch(session, world):
    assert svc.approved_corrections_waiting(session) == 0
    c1 = svc.propose_correction(session, world["seg_price"].id, "sentiment", "neu", world["reviewer"].id)
    c2 = svc.propose_correction(session, world["seg_service"].id, "sentiment", "neu", world["reviewer"].id)
    svc.approve_correction(session, c1.id, world["boss"].id)
    assert svc.approved_corrections_waiting(session) == 1  # c2 is still pending
    svc.approve_correction(session, c2.id, world["boss"].id)
    assert svc.approved_corrections_waiting(session) == 2
    assert not svc.retraining_ready(session)
    assert svc.retraining_ready(session, threshold=2)

    batch = svc.take_training_batch(session)
    assert [b.id for b in batch] == [c1.id, c2.id]
    assert svc.approved_corrections_waiting(session) == 0


def test_pending_cannot_be_marked_used_for_training(session, world):
    c = svc.propose_correction(session, world["seg_price"].id, "sentiment", "neu", world["reviewer"].id)
    c.used_for_training_at = text("now()") if session.bind.dialect.name == "postgresql" else __import__("datetime").datetime.now()
    with pytest.raises(IntegrityError):
        session.flush()


# ------------------------------------------------------------------ issues
def test_issue_full_path_with_history(session, world):
    issue = svc.open_issue(session, "B13 price complaints", world["b13"].id, world["price"].id,
                           world["handler"].id, assigned_to=world["handler"].id)
    assert issue.status == "new" and len(issue.history) == 1 and issue.history[0].from_status is None

    svc.change_issue_status(session, issue.id, "under_investigation", world["handler"].id, "looking")
    svc.change_issue_status(session, issue.id, "action_taken", world["handler"].id, "price reviewed")
    assert issue.action_taken_at is not None
    svc.change_issue_status(session, issue.id, "resolved", world["boss"].id)
    assert issue.status == "resolved" and issue.resolved_at is not None
    assert [(h.from_status, h.to_status) for h in issue.history] == [
        (None, "new"), ("new", "under_investigation"),
        ("under_investigation", "action_taken"), ("action_taken", "resolved")]


def test_issue_cannot_skip_steps(session, world):
    issue = svc.open_issue(session, "x", world["b13"].id, world["price"].id, world["handler"].id)
    with pytest.raises(WorkflowError):
        svc.change_issue_status(session, issue.id, "resolved", world["handler"].id)


def test_issue_reopen_clears_resolved_at(session, world):
    issue = svc.open_issue(session, "x", world["b13"].id, world["price"].id, world["handler"].id)
    for s in ("under_investigation", "action_taken", "resolved", "under_investigation"):
        svc.change_issue_status(session, issue.id, s, world["handler"].id)
    assert issue.status == "under_investigation" and issue.resolved_at is None


def test_reviewer_cannot_handle_issues(session, world):
    with pytest.raises(WorkflowError):
        svc.open_issue(session, "x", world["b13"].id, world["price"].id, world["reviewer"].id)


def test_issue_needs_product_and_aspect(session, world):
    from app.db.admin_models import Issue
    session.add(Issue(title="x", product_id=None, aspect_id=world["price"].id, created_by=world["boss"].id))
    with pytest.raises(IntegrityError):
        session.flush()


# ------------------------------------------------------------------ alerts
def test_critical_alert_idempotent_per_comment(session, world):
    a = svc.raise_alert(session, "critical_incident", "Gas leak reported", "critical",
                        comment_id=world["comment"].id)
    assert a is not None
    assert svc.raise_alert(session, "critical_incident", "Gas leak reported", "critical",
                           comment_id=world["comment"].id) is None
    # the session is still usable after the duplicate
    assert session.query(Alert).count() == 1


def test_critical_alert_needs_comment(session):
    with pytest.raises(IntegrityError):
        svc.raise_alert(session, "critical_incident", "no comment")


def test_one_open_trend_alert_per_target(session, world):
    kw = dict(product_id=world["b13"].id, aspect_id=world["price"].id)
    a = svc.raise_alert(session, "trend_spike", "B13 price +60%", "high", **kw)
    assert svc.raise_alert(session, "trend_spike", "again", "high", **kw) is None
    # other type on same target is fine
    assert svc.raise_alert(session, "recurring_complaint", "recurring", "medium", **kw) is not None
    # null aspect is also deduplicated
    assert svc.raise_alert(session, "trend_spike", "B13 overall", product_id=world["b13"].id) is not None
    assert svc.raise_alert(session, "trend_spike", "B13 overall", product_id=world["b13"].id) is None
    # once handled, a new one for the same target is allowed
    svc.dismiss_alert(session, a.id, world["boss"].id, "false alarm")
    assert svc.raise_alert(session, "trend_spike", "B13 price +70%", "high", **kw) is not None


def test_acknowledge_links_issue_and_blocks_double_handling(session, world):
    a = svc.raise_alert(session, "recurring_complaint", "B13 price", product_id=world["b13"].id,
                        aspect_id=world["price"].id)
    issue = svc.open_issue(session, "B13 price", world["b13"].id, world["price"].id, world["handler"].id)
    svc.acknowledge_alert(session, a.id, world["handler"].id, issue_id=issue.id)
    assert a.status == "acknowledged" and a.issue_id == issue.id and a.handled_by == world["handler"].id
    with pytest.raises(WorkflowError):
        svc.dismiss_alert(session, a.id, world["boss"].id)


def test_trend_alert_needs_target(session):
    with pytest.raises(IntegrityError):
        svc.raise_alert(session, "trend_spike", "no target")


def test_db_blocks_open_alert_with_handler(session, world):
    a = svc.raise_alert(session, "recurring_complaint", "x", product_id=world["b13"].id)
    a.handled_by = world["boss"].id  # still 'open'
    with pytest.raises(IntegrityError):
        session.flush()