"""Dashboard numbers. Every endpoint accepts the same filters as the comments list."""
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.filters import CommentFilters, comment_filters, filtered_comment_ids, overall_view
from app.api import schemas as s
from app.db.admin_models import Alert, Correction, Issue
from app.db.models import Aspect, Comment, CommentProduct, Product, Segment
from app.services.admin import RETRAIN_THRESHOLD, approved_corrections_waiting

router = APIRouter(tags=["stats"])


def _counts(rows) -> s.SentimentCounts:
    """rows = iterable of (sentiment, count)."""
    return s.SentimentCounts(**{k: v for k, v in rows if k in ("pos", "neu", "neg", "mixed")})


@router.get("/overview", response_model=s.Overview)
def overview(f: CommentFilters = Depends(comment_filters), db: Session = Depends(get_db)):
    ids = filtered_comment_ids(f).subquery()
    in_scope = Comment.id.in_(select(ids.c.id))

    status = dict(db.execute(select(Comment.review_status, func.count()).where(in_scope).group_by(Comment.review_status)).all())
    overall = db.execute(
        select(overall_view.c.overall_sentiment, func.count())
        .where(overall_view.c.comment_id.in_(select(ids.c.id)))
        .group_by(overall_view.c.overall_sentiment)
    )
    total, avg_conf, undated, first, last = db.execute(
        select(
            func.count(),
            func.avg(Comment.model_confidence),
            func.count().filter(Comment.commented_at.is_(None)),
            func.min(Comment.commented_at),
            func.max(Comment.commented_at),
        ).where(in_scope)
    ).one()
    return s.Overview(
        total_comments=total,
        auto_accepted=status.get("auto_accepted", 0),
        needs_review=status.get("needs_review", 0),
        confirmed=status.get("confirmed", 0),
        corrected=status.get("corrected", 0),
        sentiment=_counts(overall),
        avg_confidence=round(avg_conf, 4) if avg_conf is not None else None,
        undated_comments=undated,
        first_comment_at=first,
        last_comment_at=last,
        pending_corrections=db.scalar(select(func.count()).select_from(Correction).where(Correction.status == "pending")),
        approved_waiting_retraining=approved_corrections_waiting(db),
        retrain_threshold=RETRAIN_THRESHOLD,
        open_alerts=db.scalar(select(func.count()).select_from(Alert).where(Alert.status == "open")),
        open_issues=db.scalar(select(func.count()).select_from(Issue).where(Issue.status != "resolved")),
    )


@router.get("/sentiment-breakdown", response_model=s.SentimentBreakdown)
def sentiment_breakdown(f: CommentFilters = Depends(comment_filters), db: Session = Depends(get_db)):
    ids = filtered_comment_ids(f).subquery()
    overall = db.execute(
        select(overall_view.c.overall_sentiment, func.count())
        .where(overall_view.c.comment_id.in_(select(ids.c.id)))
        .group_by(overall_view.c.overall_sentiment)
    )
    model = db.execute(
        select(Comment.model_sentiment, func.count())
        .where(Comment.id.in_(select(ids.c.id)))
        .group_by(Comment.model_sentiment)
    )
    segments = db.execute(
        select(Segment.sentiment, func.count())
        .where(Segment.comment_id.in_(select(ids.c.id)))
        .group_by(Segment.sentiment)
    )
    return s.SentimentBreakdown(overall=_counts(overall), model=_counts(model), segments=_counts(segments))


@router.get("/aspect-sentiment", response_model=list[s.AspectSentimentRow])
def aspect_sentiment(f: CommentFilters = Depends(comment_filters), db: Session = Depends(get_db)):
    ids = filtered_comment_ids(f).subquery()
    n = lambda label: func.count().filter(Segment.sentiment == label).label(label)  # noqa: E731
    rows = db.execute(
        select(Aspect.name, n("pos"), n("neu"), n("neg"), func.count().label("total"))
        .join(Segment, Segment.aspect_id == Aspect.id)
        .where(Segment.comment_id.in_(select(ids.c.id)))
        .group_by(Aspect.name)
        .order_by(func.count().desc(), Aspect.name)
    )
    return [s.AspectSentimentRow(aspect=r[0], pos=r[1], neu=r[2], neg=r[3], total=r[4]) for r in rows]


@router.get("/products", response_model=s.ProductsOut)
def products(f: CommentFilters = Depends(comment_filters), db: Session = Depends(get_db)):
    ids = filtered_comment_ids(f).subquery()
    n = lambda label: func.count().filter(overall_view.c.overall_sentiment == label).label(label)  # noqa: E731
    rows = db.execute(
        select(Product.id, Product.name, Product.family, func.count().label("total"), n("pos"), n("neu"), n("neg"), n("mixed"))
        .join(CommentProduct, CommentProduct.product_id == Product.id)
        .join(overall_view, overall_view.c.comment_id == CommentProduct.comment_id)
        .where(CommentProduct.comment_id.in_(select(ids.c.id)))
        .group_by(Product.id, Product.name, Product.family)
        .order_by(func.count().desc(), Product.name)
    )
    items = [
        s.ProductRow(id=r[0], name=r[1], family=r[2], total=r[3], pos=r[4], neu=r[5], neg=r[6], mixed=r[7])
        for r in rows
    ]
    without = db.scalar(
        select(func.count())
        .select_from(Comment)
        .where(Comment.id.in_(select(ids.c.id)), ~Comment.id.in_(select(CommentProduct.comment_id)))
    )
    return s.ProductsOut(items=items, comments_without_product=without)


def _bucket(db: Session, col, granularity: str):
    """Group a timestamp column by day / week (Monday) / month, on PostgreSQL and SQLite."""
    if db.bind.dialect.name == "postgresql":
        return cast(func.date_trunc(granularity, func.timezone("UTC", col)), Date)
    if granularity == "day":
        return func.strftime("%Y-%m-%d", col)
    if granularity == "month":
        return func.strftime("%Y-%m-01", col)
    return func.date(col, "weekday 0", "-6 days")  # Monday of that week


@router.get("/timeline", response_model=s.TimelineOut)
def timeline(
    basis: Literal["commented", "ingested"] = Query("commented", description="date the customer wrote it, or the date it was imported"),
    granularity: Literal["day", "week", "month"] = "day",
    f: CommentFilters = Depends(comment_filters),
    db: Session = Depends(get_db),
):
    ids = filtered_comment_ids(f).subquery()
    col = Comment.commented_at if basis == "commented" else Comment.ingested_at
    period = _bucket(db, col, granularity).label("period")
    n = lambda label: func.count().filter(overall_view.c.overall_sentiment == label).label(label)  # noqa: E731
    rows = db.execute(
        select(period, n("pos"), n("neu"), n("neg"), n("mixed"), func.count().label("total"))
        .select_from(Comment)
        .join(overall_view, overall_view.c.comment_id == Comment.id)
        .where(Comment.id.in_(select(ids.c.id)), col.is_not(None))
        .group_by(period)
        .order_by(period)
    )
    points = [
        s.TimelinePoint(period=str(r[0])[:10], pos=r[1], neu=r[2], neg=r[3], mixed=r[4], total=r[5]) for r in rows
    ]
    undated = db.scalar(select(func.count()).select_from(Comment).where(Comment.id.in_(select(ids.c.id)), col.is_(None)))
    return s.TimelineOut(basis=basis, granularity=granularity, points=points, undated_comments=undated)