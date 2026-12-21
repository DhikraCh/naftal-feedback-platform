"""The comment filters shared by every endpoint, and the comment_overall view as a SQLAlchemy table."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal, Optional

from fastapi import Query
from sqlalchemy import Column, Integer, MetaData, String, Table, exists, select

from app.db.models import Aspect, Comment, CommentProduct, Product, Segment

Overall = Literal["pos", "neu", "neg", "mixed"]
ReviewStatus = Literal["auto_accepted", "needs_review", "corrected"]

# The SQL view created by migration 0002 (mixed / overall sentiment derived from segments).
overall_view = Table(
    "comment_overall",
    MetaData(),
    Column("comment_id", Integer, primary_key=True),
    Column("overall_sentiment", String),
)


@dataclass
class CommentFilters:
    sentiment: Optional[str] = None  # overall: pos / neu / neg / mixed
    aspect: Optional[str] = None  # comment has a segment about this aspect
    product: Optional[str] = None  # comment mentions this product
    review_status: Optional[str] = None
    needs_review: Optional[bool] = None  # shortcut for review_status=needs_review
    date_from: Optional[date] = None  # on commented_at, inclusive
    date_to: Optional[date] = None  # on commented_at, inclusive
    q: Optional[str] = None  # text contains


def comment_filters(
    sentiment: Optional[Overall] = Query(None),
    aspect: Optional[str] = Query(None),
    product: Optional[str] = Query(None),
    review_status: Optional[ReviewStatus] = Query(None),
    needs_review: Optional[bool] = Query(None),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    q: Optional[str] = Query(None, max_length=200),
) -> CommentFilters:
    return CommentFilters(sentiment, aspect, product, review_status, needs_review, date_from, date_to, q)


def _utc_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def filtered_comment_ids(f: CommentFilters):
    """SELECT comments.id for every comment that passes the filters (use it as a subquery)."""
    stmt = select(Comment.id).join(overall_view, overall_view.c.comment_id == Comment.id)
    if f.sentiment:
        stmt = stmt.where(overall_view.c.overall_sentiment == f.sentiment)
    if f.review_status:
        stmt = stmt.where(Comment.review_status == f.review_status)
    if f.needs_review is True:
        stmt = stmt.where(Comment.review_status == "needs_review")
    elif f.needs_review is False:
        stmt = stmt.where(Comment.review_status != "needs_review")
    if f.aspect:
        stmt = stmt.where(
            exists().where(
                Segment.comment_id == Comment.id, Segment.aspect_id == Aspect.id, Aspect.name == f.aspect
            )
        )
    if f.product:
        stmt = stmt.where(
            exists().where(
                CommentProduct.comment_id == Comment.id,
                CommentProduct.product_id == Product.id,
                Product.name == f.product,
            )
        )
    if f.date_from:
        stmt = stmt.where(Comment.commented_at >= _utc_start(f.date_from))
    if f.date_to:
        stmt = stmt.where(Comment.commented_at < _utc_start(f.date_to) + timedelta(days=1))
    if f.q:
        stmt = stmt.where(Comment.text.ilike(f"%{f.q.strip()}%"))
    return stmt