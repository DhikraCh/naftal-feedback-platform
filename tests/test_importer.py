"""Importer tests (SQLite in memory, tables from the models)."""
import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.db.models import Aspect, Base, Comment, Segment
from app.importer import import_records, load_records

SAMPLE = Path(__file__).resolve().parents[1] / "sample_pipeline_output.json"


@pytest.fixture()
def imp_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def good(text="station propre", **kw):
    return {"comment": text, "model_sentiment": "pos", "confidence": 0.9,
            "segments": [{"aspect": "cleanliness", "text": text, "sentiment": "pos", "confidence": 0.9}],
            "products": [], "needs_review": False, "review_reasons": [], **kw}


def test_sample_file_report(imp_session):
    report = import_records(imp_session, load_records(SAMPLE))
    assert (report.total, report.inserted, report.duplicates, len(report.rejected)) == (6, 3, 1, 2)
    assert report.inserted_needs_review == 1
    assert imp_session.scalar(select(func.count()).select_from(Comment)) == 3
    assert report.new_aspects == ["availability", "cleanliness", "price", "service"]
    assert report.new_products == ["B13"]
    assert report.new_review_reasons == ["low_confidence"]


def test_long_sentiment_names_are_converted(imp_session):
    import_records(imp_session, load_records(SAMPLE))
    c = imp_session.scalar(select(Comment).where(Comment.text.like("station propre%")))
    assert c.model_sentiment == "pos" and [s.sentiment for s in c.segments] == ["pos", "pos"]


def test_second_run_adds_nothing(imp_session):
    records = [good("a"), good("b")]
    assert import_records(imp_session, records).inserted == 2
    again = import_records(imp_session, records)
    assert (again.inserted, again.duplicates) == (0, 2)


def test_bad_record_is_skipped_and_leaves_nothing(imp_session):
    bad = good("bad one", segments=[{"aspect": "price", "text": "x", "sentiment": "pos", "confidence": 1.7}])
    report = import_records(imp_session, [good("first"), bad, good("last")])
    assert report.inserted == 2 and len(report.rejected) == 1
    assert "confidence" in report.rejected[0][1] and report.rejected[0][0] == 2
    assert imp_session.scalar(select(func.count()).select_from(Comment).where(Comment.text == "bad one")) == 0
    assert "price" not in report.new_aspects  # the rejected record created no aspect


def test_database_level_failure_rolls_back_only_that_record(imp_session):
    # passes validation, but the database CHECK on review_status/model rules must not break the others
    weird = good("weird", segments=[{"aspect": "x" * 300, "text": "t", "sentiment": "pos", "confidence": 0.5}])
    report = import_records(imp_session, [good("one"), weird, good("two")])
    assert report.inserted + len(report.rejected) == 3
    assert imp_session.scalar(select(func.count()).select_from(Comment).where(Comment.text == "weird")) in (0, 1)
    assert imp_session.scalar(select(func.count()).select_from(Comment).where(Comment.text.in_(["one", "two"]))) == 2


def test_dates_and_external_id_make_comments_distinct(imp_session):
    a = good("same text", commented_at="2026-12-01T09:00:00Z")
    b = good("same text", commented_at="2026-12-02T09:00:00Z")
    assert import_records(imp_session, [a, b]).inserted == 2


def test_bad_date_rejected(imp_session):
    report = import_records(imp_session, [good("d", commented_at="yesterday")])
    assert report.inserted == 0 and "commented_at" in report.rejected[0][1]


def test_jsonl_with_broken_line(tmp_path, imp_session):
    f = tmp_path / "out.jsonl"
    f.write_text(json.dumps(good("l1"), ensure_ascii=False) + "\n{not json\n" + json.dumps(good("l3")), encoding="utf-8")
    report = import_records(imp_session, load_records(f))
    assert report.inserted == 2 and len(report.rejected) == 1


def test_arabic_text_round_trip(tmp_path, imp_session):
    text = "الغاز غالي بزاف والخدمة مليحة"
    f = tmp_path / "ar.json"
    f.write_text(json.dumps([good(text)], ensure_ascii=False), encoding="utf-8")
    import_records(imp_session, load_records(f))
    assert imp_session.scalar(select(Comment.text)) == text