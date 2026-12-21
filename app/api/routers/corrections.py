"""Corrections: reviewers propose, admins approve or reject. All rules live in app/services/admin.py."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api import schemas as s
from app.api.deps import acting_admin_id, get_db
from app.db.admin_models import Admin, Correction
from app.db.models import Comment, Segment
from app.services import admin as svc

router = APIRouter(tags=["corrections"])


def workflow_http_error(exc: svc.WorkflowError) -> HTTPException:
    """Translate a business-rule error into the right HTTP status."""
    msg = str(exc)
    if "not allowed" in msg or "inactive" in msg:
        return HTTPException(status_code=403, detail=msg)
    if "not found" in msg:
        return HTTPException(status_code=404, detail=msg)
    return HTTPException(status_code=409, detail=msg)


def fetch_corrections(db: Session, *where, limit: int = 200, offset: int = 0) -> list[s.CorrectionOut]:
    rows = db.execute(
        select(Correction, Admin.full_name, Segment.text, Comment.text)
        .join(Comment, Comment.id == Correction.comment_id)
        .join(Admin, Admin.id == Correction.proposed_by)
        .outerjoin(Segment, Segment.id == Correction.segment_id)  # no segment = fix on the whole comment
        .where(*where)
        .order_by(Correction.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [
        s.CorrectionOut(
            id=c.id, segment_id=c.segment_id, comment_id=c.comment_id, field=c.field,
            old_value=c.old_value, new_value=c.new_value, new_sentiment=c.new_sentiment,
            reason=c.reason, status=c.status,
            proposed_by=c.proposed_by, proposed_by_name=name, proposed_at=c.proposed_at,
            reviewed_by=c.reviewed_by, reviewed_at=c.reviewed_at, reject_reason=c.reject_reason,
            segment_text=seg_text, comment_text=comment_text,
        )
        for c, name, seg_text, comment_text in rows
    ]


def _one(db: Session, correction_id: int) -> s.CorrectionOut:
    return fetch_corrections(db, Correction.id == correction_id)[0]


@router.get("/admins", response_model=list[s.AdminOut])
def list_admins(db: Session = Depends(get_db)):
    """For the 'acting as' picker in the top bar."""
    return db.scalars(select(Admin).where(Admin.is_active.is_(True)).order_by(Admin.full_name)).all()


@router.get("/corrections", response_model=s.CorrectionPage)
def list_corrections(
    status: Optional[str] = Query(None, pattern="^(pending|approved|rejected)$"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    where = [Correction.status == status] if status else []
    total = db.scalar(select(func.count()).select_from(Correction).where(*where))
    return s.CorrectionPage(items=fetch_corrections(db, *where, limit=limit, offset=offset), total=total)


@router.post("/corrections", response_model=s.CorrectionOut, status_code=201)
def propose(body: s.CorrectionIn, admin_id: int = Depends(acting_admin_id), db: Session = Depends(get_db)):
    try:
        if body.field in ("sentiment", "aspect"):
            correction = svc.propose_correction(
                db, body.segment_id, body.field, body.new_value, proposed_by=admin_id, reason=body.reason
            )
        else:  # whole-comment fix: comment_sentiment / add_aspect
            correction = svc.propose_comment_correction(
                db, body.comment_id, body.field, body.new_value, proposed_by=admin_id,
                reason=body.reason, new_sentiment=body.new_sentiment,
            )
        db.commit()
    except svc.WorkflowError as exc:
        db.rollback()
        raise workflow_http_error(exc)
    except IntegrityError:
        db.rollback()  # the partial unique index: one pending fix per segment field
        raise HTTPException(status_code=409, detail="The same correction is already pending")
    return _one(db, correction.id)


@router.post("/corrections/{correction_id}/approve", response_model=s.CorrectionOut)
def approve(correction_id: int, admin_id: int = Depends(acting_admin_id), db: Session = Depends(get_db)):
    try:
        svc.approve_correction(db, correction_id, admin_id)
        db.commit()
    except svc.WorkflowError as exc:
        db.rollback()
        raise workflow_http_error(exc)
    return _one(db, correction_id)


@router.post("/corrections/{correction_id}/reject", response_model=s.CorrectionOut)
def reject(
    correction_id: int,
    body: s.RejectIn | None = None,
    admin_id: int = Depends(acting_admin_id),
    db: Session = Depends(get_db),
):
    try:
        svc.reject_correction(db, correction_id, admin_id, body.reject_reason if body else None)
        db.commit()
    except svc.WorkflowError as exc:
        db.rollback()
        raise workflow_http_error(exc)
    return _one(db, correction_id)