"""Core-schema tests. Run against SQLite by default; set TEST_DATABASE_URL to a PostgreSQL URL to test there."""
import os
import pathlib
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError  # IntegrityError (CHECK/UNIQUE) or DataError (value too long)
from sqlalchemy.orm import sessionmaker

from app.db.models import Comment
from app.db.seed import EXAMPLE, seed
from app.db.session import make_engine
from app.services.ingest import ingest_prediction

ROOT = pathlib.Path(__file__).resolve().parents[1]
T0 = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)


@pytest.fixture()
def session(tmp_path):
    url = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tmp_path}/test.db"
    env = {**os.environ, "DATABASE_URL": url, "PYTHONPATH": str(ROOT)}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True)
    engine = make_engine(url)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()
    if os.getenv("TEST_DATABASE_URL"):
        subprocess.run([sys.executable, "-m", "alembic", "downgrade", "base"], cwd=ROOT, env=env, check=True)


def overall(session, comment_id):
    return session.execute(
        text("SELECT overall_sentiment FROM comment_overall WHERE comment_id=:i"), {"i": comment_id}
    ).scalar_one()


def count(session, table):
    return session.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()


def simple(comment, **kw):
    return {"comment": comment, "model_sentiment": "neg", "confidence": 0.8, "segments": [],
            "products": [], "needs_review": False, "review_reasons": [], **kw}


def test_example_comment_is_stored_and_mixed_is_derived(session):
    with session.begin():
        seed(session)
        c, created = ingest_prediction(session, EXAMPLE)
        cid = c.id
    assert created
    c = session.get(Comment, cid)
    assert c.model_sentiment == "pos" and c.review_status == "needs_review"
    assert [(s.aspect.name, s.sentiment) for s in c.segments] == [("price", "neg"), ("service", "pos")]
    assert c.products == []
    assert [r.name for r in c.review_reasons] == ["low_confidence"]
    assert overall(session, cid) == "mixed"


def test_overall_without_segments_uses_model_sentiment(session):
    with session.begin():
        cid = ingest_prediction(session, simple("merci", model_sentiment="pos"))[0].id
    assert overall(session, cid) == "pos"
    assert session.get(Comment, cid).review_status == "auto_accepted"


def test_overall_follows_a_corrected_segment(session):
    with session.begin():
        cid = ingest_prediction(session, EXAMPLE)[0].id
    assert overall(session, cid) == "mixed"
    session.rollback()  # the read above opened a transaction; end it before starting a new one
    with session.begin():
        session.get(Comment, cid).segments[0].sentiment = "pos"  # admin fixes the price segment
    assert overall(session, cid) == "pos"


def test_reimporting_the_same_comment_is_a_noop(session):
    with session.begin():
        a, created_a = ingest_prediction(session, EXAMPLE, commented_at=T0)
        b, created_b = ingest_prediction(session, EXAMPLE, commented_at=T0)
        same_row = a.id == b.id
    assert created_a and not created_b and same_row
    # also with different spacing / letter case in the text
    with session.begin():
        _, created_c = ingest_prediction(session, {**EXAMPLE, "comment": "  PRIX ghali   bzaf mais service mli7 "}, commented_at=T0)
    assert not created_c
    assert count(session, "comments") == 1 and count(session, "segments") == 2


def test_same_text_different_time_or_external_id_are_different_comments(session):
    p = simple("B13 tsarrab")
    with session.begin():
        ingest_prediction(session, p, commented_at=T0)
        ingest_prediction(session, p, commented_at=T0 + timedelta(days=1))
        ingest_prediction(session, p, commented_at=T0, external_id="row-77")
    assert count(session, "comments") == 3


def test_received_time_never_matters(session):
    """Same submission imported twice at different moments must not duplicate."""
    p = simple("B13 tsarrab")
    with session.begin():
        ingest_prediction(session, p, commented_at=T0)
    session.execute(text("UPDATE comments SET ingested_at = '2020-01-01 00:00:00'"))
    session.commit()
    with session.begin():
        _, created = ingest_prediction(session, p, commented_at=T0)
    assert not created


def test_database_itself_rejects_duplicate_hash(session):
    with session.begin():
        cid = ingest_prediction(session, simple("a"))[0].id
        h = session.get(Comment, cid).dedup_hash
    session.rollback()
    with pytest.raises(DBAPIError):
        with session.begin():
            session.add(Comment(text="other", dedup_hash=h, model_sentiment="neg", model_confidence=0.5))


def test_products_many_to_many_and_no_duplicates(session):
    p = simple("B13 tsarrab", segments=[{"aspect": "Quality", "text": "tsarrab", "sentiment": "neg", "confidence": 0.8}],
               products=["B13", "B13"])
    with session.begin():
        ingest_prediction(session, p)
        ingest_prediction(session, {**p, "comment": "B13 again"})
    assert count(session, "products") == 1  # the same product is shared by two comments
    assert session.execute(text("SELECT COUNT(*) FROM aspects WHERE name='quality'")).scalar_one() == 1
    assert count(session, "comment_products") == 2


def test_database_rejects_bad_values(session):
    for bad in (simple("x", model_sentiment="mixed"),   # 'mixed' is not storable
                simple("y", confidence=1.5),            # confidence out of range
                simple("")):                            # empty text
        with pytest.raises(DBAPIError):
            with session.begin():
                ingest_prediction(session, bad)
        session.rollback()


def test_failure_halfway_leaves_nothing(session):
    bad = {**EXAMPLE, "segments": [EXAMPLE["segments"][0], {**EXAMPLE["segments"][1], "sentiment": "wrong"}]}
    with pytest.raises(DBAPIError):
        with session.begin():
            ingest_prediction(session, bad)
    session.rollback()
    assert session.scalar(select(Comment)) is None


def test_deleting_comment_cascades(session):
    with session.begin():
        cid = ingest_prediction(session, EXAMPLE)[0].id
    with session.begin():
        session.delete(session.get(Comment, cid))
    assert count(session, "segments") == 0
    assert count(session, "comment_review_reasons") == 0