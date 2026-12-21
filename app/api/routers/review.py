"""Review queue actions: confirm ("the model was right") and the random accuracy audit."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import schemas as s
from app.api.deps import acting_admin_id, get_db
from app.api.filters import overall_view
from app.api.routers.comments import _LOAD, _row  # same row shape as the comment list
from app.api.routers.corrections import workflow_http_error
from app.db.models import Comment
from app.services import admin as svc

router = APIRouter(tags=["review"])


@router.post("/comments/{comment_id}/confirm", response_model=s.CommentRow)
def confirm(comment_id: int, admin_id: int = Depends(acting_admin_id), db: Session = Depends(get_db)):
    """A reviewer checked the comment and the model's answer is right: it leaves the review queue."""
    try:
        svc.confirm_comment(db, comment_id, admin_id)
        db.commit()
    except svc.WorkflowError as exc:
        db.rollback()
        raise workflow_http_error(exc)
    comment, overall = db.execute(
        select(Comment, overall_view.c.overall_sentiment)
        .join(overall_view, overall_view.c.comment_id == Comment.id)
        .where(Comment.id == comment_id)
        .options(*_LOAD)
    ).one()
    return s.CommentRow(**_row(comment, overall))


@router.post("/review/audit-sample", response_model=s.AuditSampleOut)
def audit_sample(body: s.AuditSampleIn, admin_id: int = Depends(acting_admin_id), db: Session = Depends(get_db)):
    """Admin only: pull n random auto-accepted comments into the queue to measure real accuracy."""
    try:
        pulled = svc.sample_for_audit(db, body.n, admin_id)
        db.commit()
    except svc.WorkflowError as exc:
        db.rollback()
        raise workflow_http_error(exc)
    return s.AuditSampleOut(pulled_in=pulled)


@router.get("/review/audit-summary", response_model=s.AuditSummary)
def audit_summary(db: Session = Depends(get_db)):
    return s.AuditSummary(**svc.audit_summary(db))