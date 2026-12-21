"""Issues: an admin groups related complaints, assigns an owner and a status, and closes the issue.

All rules (who may do what, allowed status moves) live in app/services/admin.py.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.api import schemas as s
from app.api.deps import acting_admin_id, get_db
from app.api.filters import overall_view
from app.api.routers.corrections import workflow_http_error
from app.db.admin_models import Admin, Issue, IssueComment, IssueStatusHistory
from app.db.models import Aspect, Comment, CommentProduct, Product, Segment
from app.services import admin as svc

router = APIRouter(tags=["issues"])

Owner = aliased(Admin)


def _rows(db: Session, *where, limit: int = 200, offset: int = 0) -> list[s.IssueRow]:
    counts = (
        select(IssueComment.issue_id, func.count().label("n")).group_by(IssueComment.issue_id).subquery()
    )
    rows = db.execute(
        select(Issue, Product.name, Aspect.name, Owner.full_name, func.coalesce(counts.c.n, 0))
        .join(Product, Product.id == Issue.product_id)
        .join(Aspect, Aspect.id == Issue.aspect_id)
        .outerjoin(Owner, Owner.id == Issue.assigned_to)
        .outerjoin(counts, counts.c.issue_id == Issue.id)
        .where(*where)
        .order_by(Issue.updated_at.desc(), Issue.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [
        s.IssueRow(
            id=i.id, title=i.title, status=i.status, product_id=i.product_id, product=product,
            aspect_id=i.aspect_id, aspect=aspect, assigned_to=i.assigned_to, assigned_to_name=owner,
            comment_count=n, created_at=i.created_at, updated_at=i.updated_at, resolved_at=i.resolved_at,
        )
        for i, product, aspect, owner, n in rows
    ]


def _detail(db: Session, issue_id: int) -> s.IssueDetail:
    row = (_rows(db, Issue.id == issue_id) or [None])[0]
    if row is None:
        raise HTTPException(status_code=404, detail=f"issue {issue_id} not found")
    issue = db.get(Issue, issue_id)
    creator = db.get(Admin, issue.created_by).full_name
    comments = db.execute(
        select(Comment, overall_view.c.overall_sentiment, IssueComment.added_at)
        .join(IssueComment, IssueComment.comment_id == Comment.id)
        .join(overall_view, overall_view.c.comment_id == Comment.id)
        .where(IssueComment.issue_id == issue_id)
        .order_by(IssueComment.added_at.desc(), Comment.id.desc())
    )
    history = db.execute(
        select(IssueStatusHistory, Admin.full_name)
        .join(Admin, Admin.id == IssueStatusHistory.changed_by)
        .where(IssueStatusHistory.issue_id == issue_id)
        .order_by(IssueStatusHistory.id)
    )
    return s.IssueDetail(
        **row.model_dump(),
        description=issue.description,
        created_by_name=creator,
        action_taken_at=issue.action_taken_at,
        allowed_next=sorted(svc.ISSUE_TRANSITIONS.get(issue.status, set())),
        comments=[
            s.IssueCommentOut(
                id=c.id, text=c.text, overall_sentiment=overall, commented_at=c.commented_at,
                ingested_at=c.ingested_at, added_at=added_at,
            )
            for c, overall, added_at in comments
        ],
        history=[
            s.IssueHistoryOut(
                from_status=h.from_status, to_status=h.to_status, changed_by_name=name,
                changed_at=h.changed_at, note=h.note,
            )
            for h, name in history
        ],
    )


def _run(db: Session, action):
    """Run a service call, commit, and turn a broken business rule into the right HTTP error."""
    try:
        result = action()
        db.commit()
        return result
    except svc.WorkflowError as exc:
        db.rollback()
        raise workflow_http_error(exc)


@router.get("/issues", response_model=s.IssuePage)
def list_issues(
    status: Optional[s.IssueStatus] = None,
    open_only: bool = Query(False, description="everything except resolved"),
    assigned_to: Optional[int] = None,
    product_id: Optional[int] = None,
    aspect_id: Optional[int] = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    where = []
    if status:
        where.append(Issue.status == status)
    if open_only:
        where.append(Issue.status != "resolved")
    if assigned_to:
        where.append(Issue.assigned_to == assigned_to)
    if product_id:
        where.append(Issue.product_id == product_id)
    if aspect_id:
        where.append(Issue.aspect_id == aspect_id)
    total = db.scalar(select(func.count()).select_from(Issue).where(*where))
    return s.IssuePage(items=_rows(db, *where, limit=limit, offset=offset), total=total)


@router.get("/issue-candidates", response_model=list[s.IssueCandidate])
def issue_candidates(
    product_id: int,
    aspect_id: int,
    issue_id: Optional[int] = Query(None, description="leave out comments already linked to this issue"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """Negative complaints about this product + aspect: the comments an admin would group into an issue."""
    stmt = (
        select(Comment, overall_view.c.overall_sentiment)
        .join(overall_view, overall_view.c.comment_id == Comment.id)
        .where(
            Comment.id.in_(select(CommentProduct.comment_id).where(CommentProduct.product_id == product_id)),
            Comment.id.in_(
                select(Segment.comment_id).where(Segment.aspect_id == aspect_id, Segment.sentiment == "neg")
            ),
        )
        .order_by(func.coalesce(Comment.commented_at, Comment.ingested_at).desc(), Comment.id.desc())
        .limit(limit)
    )
    if issue_id:
        stmt = stmt.where(Comment.id.not_in(select(IssueComment.comment_id).where(IssueComment.issue_id == issue_id)))
    return [
        s.IssueCandidate(
            id=c.id, text=c.text, overall_sentiment=o, commented_at=c.commented_at, ingested_at=c.ingested_at
        )
        for c, o in db.execute(stmt)
    ]


@router.get("/issues/{issue_id}", response_model=s.IssueDetail)
def get_issue(issue_id: int, db: Session = Depends(get_db)):
    return _detail(db, issue_id)


@router.post("/issues", response_model=s.IssueDetail, status_code=201)
def create_issue(body: s.IssueIn, admin_id: int = Depends(acting_admin_id), db: Session = Depends(get_db)):
    issue = _run(
        db,
        lambda: svc.open_issue(
            db, body.title, body.product_id, body.aspect_id, created_by=admin_id,
            description=body.description, assigned_to=body.assigned_to, comment_ids=body.comment_ids,
        ),
    )
    return _detail(db, issue.id)


@router.patch("/issues/{issue_id}", response_model=s.IssueDetail)
def edit_issue(issue_id: int, body: s.IssuePatch, admin_id: int = Depends(acting_admin_id), db: Session = Depends(get_db)):
    changes = body.model_dump(exclude_unset=True)  # only what the client sent; assigned_to null = unassign
    _run(db, lambda: svc.update_issue(db, issue_id, admin_id, **changes))
    return _detail(db, issue_id)


@router.post("/issues/{issue_id}/status", response_model=s.IssueDetail)
def set_status(issue_id: int, body: s.IssueStatusIn, admin_id: int = Depends(acting_admin_id), db: Session = Depends(get_db)):
    _run(db, lambda: svc.change_issue_status(db, issue_id, body.to_status, admin_id, body.note))
    return _detail(db, issue_id)


@router.post("/issues/{issue_id}/comments", response_model=s.IssueDetail)
def add_comments(issue_id: int, body: s.IssueCommentsIn, admin_id: int = Depends(acting_admin_id), db: Session = Depends(get_db)):
    _run(db, lambda: svc.add_issue_comments(db, issue_id, body.comment_ids, admin_id))
    return _detail(db, issue_id)


@router.delete("/issues/{issue_id}/comments/{comment_id}", response_model=s.IssueDetail)
def remove_comment(issue_id: int, comment_id: int, admin_id: int = Depends(acting_admin_id), db: Session = Depends(get_db)):
    _run(db, lambda: svc.remove_issue_comment(db, issue_id, comment_id, admin_id))
    return _detail(db, issue_id)