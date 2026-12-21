"""Comment list (filters, sorting, pagination), single comment with its segments, and lookup lists."""
import math
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api import schemas as s
from app.api.deps import get_db
from app.api.filters import CommentFilters, comment_filters, filtered_comment_ids, overall_view
from app.api.routers.corrections import fetch_corrections
from app.db.admin_models import Admin, CommentConfirmation, Correction
from app.db.models import Aspect, Comment, Product, ReviewReason, Segment

router = APIRouter(tags=["comments"])

SORTS = {
    "newest": lambda: (func.coalesce(Comment.commented_at, Comment.ingested_at).desc(), Comment.id.desc()),
    "oldest": lambda: (func.coalesce(Comment.commented_at, Comment.ingested_at).asc(), Comment.id.asc()),
    "confidence_asc": lambda: (Comment.model_confidence.asc(), Comment.id.asc()),  # least sure first (review queue)
    "confidence_desc": lambda: (Comment.model_confidence.desc(), Comment.id.asc()),
}


def _row(c: Comment, overall: str) -> dict:
    return dict(
        id=c.id, text=c.text, overall_sentiment=overall, model_sentiment=c.model_sentiment,
        model_confidence=c.model_confidence, review_status=c.review_status,
        commented_at=c.commented_at, ingested_at=c.ingested_at,
        products=sorted(p.name for p in c.products),
        aspects=[s.AspectTag(aspect=g.aspect.name, sentiment=g.sentiment) for g in c.segments],
        review_reasons=sorted(r.name for r in c.review_reasons),
    )


_LOAD = (selectinload(Comment.segments).selectinload(Segment.aspect), selectinload(Comment.products), selectinload(Comment.review_reasons))


@router.get("/comments", response_model=s.CommentPage)
def list_comments(
    f: CommentFilters = Depends(comment_filters),
    sort: Literal["newest", "oldest", "confidence_asc", "confidence_desc"] = "newest",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    ids = filtered_comment_ids(f).subquery()
    total = db.scalar(select(func.count()).select_from(ids))
    rows = db.execute(
        select(Comment, overall_view.c.overall_sentiment)
        .join(overall_view, overall_view.c.comment_id == Comment.id)
        .where(Comment.id.in_(select(ids.c.id)))
        .order_by(*SORTS[sort]())
        .limit(page_size)
        .offset((page - 1) * page_size)
        .options(*_LOAD)
    ).all()
    return s.CommentPage(
        items=[s.CommentRow(**_row(c, o)) for c, o in rows],
        total=total, page=page, page_size=page_size, pages=max(1, math.ceil(total / page_size)),
    )


@router.get("/comments/{comment_id}", response_model=s.CommentDetail)
def get_comment(comment_id: int, db: Session = Depends(get_db)):
    row = db.execute(
        select(Comment, overall_view.c.overall_sentiment)
        .join(overall_view, overall_view.c.comment_id == Comment.id)
        .where(Comment.id == comment_id)
        .options(*_LOAD)
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail=f"comment {comment_id} not found")
    comment, overall = row
    by_segment: dict[int, list[s.CorrectionOut]] = {}
    comment_level: list[s.CorrectionOut] = []
    for c in reversed(fetch_corrections(db, Correction.comment_id == comment_id)):  # oldest first
        if c.segment_id is None:
            comment_level.append(c)
        else:
            by_segment.setdefault(c.segment_id, []).append(c)
    confirmation = db.execute(
        select(Admin.full_name, CommentConfirmation.confirmed_at)
        .join(Admin, Admin.id == CommentConfirmation.confirmed_by)
        .where(CommentConfirmation.comment_id == comment_id)
    ).first()
    segments = [
        s.SegmentOut(
            id=g.id, aspect=g.aspect.name, text=g.text, sentiment=g.sentiment,
            confidence=g.confidence, position=g.position, corrections=by_segment.get(g.id, []),
        )
        for g in comment.segments
    ]
    return s.CommentDetail(
        **_row(comment, overall), segments=segments, comment_corrections=comment_level,
        confirmed_by_name=confirmation[0] if confirmation else None,
        confirmed_at=confirmation[1] if confirmation else None,
    )


@router.get("/meta", response_model=s.Meta, tags=["meta"])
def meta(db: Session = Depends(get_db)):
    """Everything the filter dropdowns and correction forms need, in one call."""
    return s.Meta(
        aspects=[s.NamedItem(id=a.id, name=a.name) for a in db.scalars(select(Aspect).order_by(Aspect.name))],
        products=[s.ProductItem(id=p.id, name=p.name, family=p.family) for p in db.scalars(select(Product).order_by(Product.name))],
        review_reasons=[s.NamedItem(id=r.id, name=r.name) for r in db.scalars(select(ReviewReason).order_by(ReviewReason.name))],
        sentiments=["pos", "neu", "neg"],
        overall_sentiments=["pos", "neu", "neg", "mixed"],
    )