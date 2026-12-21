"""Alerts: things that need attention. An admin acknowledges them (optionally linking an issue) or dismisses them."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, aliased

from app.api import schemas as s
from app.api.deps import acting_admin_id, get_db
from app.api.routers.corrections import workflow_http_error
from app.db.admin_models import ALERT_SEVERITIES, ALERT_TYPES, Admin, Alert, Issue
from app.db.models import Aspect, Comment, Product
from app.services import admin as svc

router = APIRouter(tags=["alerts"])

Handler = aliased(Admin)
SEVERITY_RANK = case({v: i for i, v in enumerate(reversed(ALERT_SEVERITIES))}, value=Alert.severity)  # critical = 0


def _rows(db: Session, *where, limit: int = 200, offset: int = 0) -> list[s.AlertOut]:
    rows = db.execute(
        select(Alert, Comment.text, Product.name, Aspect.name, Issue.title, Handler.full_name)
        .outerjoin(Comment, Comment.id == Alert.comment_id)
        .outerjoin(Product, Product.id == Alert.product_id)
        .outerjoin(Aspect, Aspect.id == Alert.aspect_id)
        .outerjoin(Issue, Issue.id == Alert.issue_id)
        .outerjoin(Handler, Handler.id == Alert.handled_by)
        .where(*where)
        # open ones first, the most severe first, then the newest
        .order_by((Alert.status != "open"), SEVERITY_RANK, Alert.created_at.desc(), Alert.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [
        s.AlertOut(
            id=a.id, type=a.type, severity=a.severity, title=a.title, message=a.message, status=a.status,
            created_at=a.created_at, comment_id=a.comment_id, comment_text=comment_text,
            product_id=a.product_id, product=product, aspect_id=a.aspect_id, aspect=aspect,
            issue_id=a.issue_id, issue_title=issue_title, handled_by_name=handler,
            handled_at=a.handled_at, dismiss_reason=a.dismiss_reason,
        )
        for a, comment_text, product, aspect, issue_title, handler in rows
    ]


def _one(db: Session, alert_id: int) -> s.AlertOut:
    rows = _rows(db, Alert.id == alert_id)
    if not rows:
        raise HTTPException(status_code=404, detail=f"alert {alert_id} not found")
    return rows[0]


@router.get("/alerts", response_model=s.AlertPage)
def list_alerts(
    status: Optional[s.AlertOut.model_fields["status"].annotation] = None,
    severity: Optional[str] = Query(None, pattern="^(" + "|".join(ALERT_SEVERITIES) + ")$"),
    type: Optional[str] = Query(None, pattern="^(" + "|".join(ALERT_TYPES) + ")$"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    where = []
    if status:
        where.append(Alert.status == status)
    if severity:
        where.append(Alert.severity == severity)
    if type:
        where.append(Alert.type == type)
    total = db.scalar(select(func.count()).select_from(Alert).where(*where))
    return s.AlertPage(items=_rows(db, *where, limit=limit, offset=offset), total=total)


@router.post("/alerts/{alert_id}/acknowledge", response_model=s.AlertOut)
def acknowledge(alert_id: int, body: s.AlertAckIn | None = None, admin_id: int = Depends(acting_admin_id), db: Session = Depends(get_db)):
    try:
        svc.acknowledge_alert(db, alert_id, admin_id, issue_id=body.issue_id if body else None)
        db.commit()
    except svc.WorkflowError as exc:
        db.rollback()
        raise workflow_http_error(exc)
    return _one(db, alert_id)


@router.post("/alerts/{alert_id}/dismiss", response_model=s.AlertOut)
def dismiss(alert_id: int, body: s.AlertDismissIn | None = None, admin_id: int = Depends(acting_admin_id), db: Session = Depends(get_db)):
    try:
        svc.dismiss_alert(db, alert_id, admin_id, reason=body.reason if body else None)
        db.commit()
    except svc.WorkflowError as exc:
        db.rollback()
        raise workflow_http_error(exc)
    return _one(db, alert_id)