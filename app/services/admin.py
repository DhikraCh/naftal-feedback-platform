"""Admin-layer workflow: corrections, issues, alerts.

Every public function takes a SQLAlchemy Session and does NOT commit:
the caller (FastAPI endpoint, script, test) owns the transaction, so a
multi-step action either fully happens or not at all.
"""
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.admin_models import (
    Admin,
    Alert,
    CommentConfirmation,
    Correction,
    Issue,
    IssueComment,
    IssueStatusHistory,
)
from app.db.models import Aspect, Comment, CommentReviewReason, Product, ReviewReason, Segment

RETRAIN_THRESHOLD = 100
SENTIMENTS = ("pos", "neu", "neg")  # same values as the CHECK on segments.sentiment
AUDIT_REASON = "audit_sample"  # review reason put on comments pulled in for an accuracy check

# Allowed issue status moves. Resolved can be reopened; action_taken can go
# back to investigation if the action did not fix it.
ISSUE_TRANSITIONS = {
    "new": {"under_investigation"},
    "under_investigation": {"action_taken"},
    "action_taken": {"resolved", "under_investigation"},
    "resolved": {"under_investigation"},
}


class WorkflowError(Exception):
    """A business rule was broken (wrong status, wrong role, unknown value...)."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _active_admin(session: Session, admin_id: int, allowed_roles: set[str]) -> Admin:
    admin = session.get(Admin, admin_id)
    if admin is None or not admin.is_active:
        raise WorkflowError(f"admin {admin_id} not found or inactive")
    if admin.role not in allowed_roles:
        raise WorkflowError(f"role '{admin.role}' is not allowed to do this")
    return admin


# --------------------------------------------------------------------------- admins
def create_admin(session: Session, email: str, full_name: str, role: str = "reviewer") -> Admin:
    admin = Admin(email=email.strip(), full_name=full_name.strip(), role=role)
    session.add(admin)
    session.flush()
    return admin


# --------------------------------------------------------------------- corrections
def propose_correction(
    session: Session,
    segment_id: int,
    field: str,
    new_value: str,
    proposed_by: int,
    reason: str | None = None,
) -> Correction:
    """A reviewer (or admin) proposes a fix. Nothing in the data changes until it is approved."""
    _active_admin(session, proposed_by, {"admin", "reviewer"})
    segment = session.get(Segment, segment_id)
    if segment is None:
        raise WorkflowError(f"segment {segment_id} not found")

    if field == "sentiment":
        if new_value not in SENTIMENTS:
            raise WorkflowError(f"sentiment must be one of {SENTIMENTS}, got '{new_value}'")
        old_value = segment.sentiment
    elif field == "aspect":
        old_value = session.get(Aspect, segment.aspect_id).name
        if session.scalar(select(Aspect.id).where(Aspect.name == new_value)) is None:
            raise WorkflowError(f"unknown aspect '{new_value}' (add it to the aspects table first)")
    else:
        raise WorkflowError(f"cannot correct field '{field}'")

    if old_value == new_value:
        raise WorkflowError("new value equals the current value")

    correction = Correction(
        comment_id=segment.comment_id,
        segment_id=segment_id,
        field=field,
        old_value=old_value,
        new_value=new_value,
        reason=reason,
        proposed_by=proposed_by,
    )
    session.add(correction)
    session.flush()  # the partial unique index rejects a 2nd pending fix on the same field
    return correction


def _get_pending(session: Session, correction_id: int) -> Correction:
    correction = session.get(Correction, correction_id, with_for_update=True)
    if correction is None:
        raise WorkflowError(f"correction {correction_id} not found")
    if correction.status != "pending":
        raise WorkflowError(f"correction {correction_id} is already {correction.status}")
    return correction


def approve_correction(session: Session, correction_id: int, admin_id: int) -> Correction:
    """Admin approves: the data is updated and the comment is marked 'corrected'."""
    _active_admin(session, admin_id, {"admin"})
    correction = _get_pending(session, correction_id)
    comment = session.get(Comment, correction.comment_id)
    stale = WorkflowError("the comment changed since this correction was proposed")
    stale_segment = WorkflowError("segment changed since this correction was proposed")  # message kept as before

    if correction.field in ("sentiment", "aspect"):
        segment = session.get(Segment, correction.segment_id)
        # The data must still be what the reviewer saw, otherwise the fix is stale.
        if correction.field == "sentiment":
            if segment.sentiment != correction.old_value:
                raise stale_segment
            segment.sentiment = correction.new_value
        else:
            current = session.get(Aspect, segment.aspect_id).name
            if current != correction.old_value:
                raise stale_segment
            segment.aspect_id = session.scalar(select(Aspect.id).where(Aspect.name == correction.new_value))
    elif correction.field == "comment_sentiment":
        if comment.segments or effective_sentiment(comment) != correction.old_value:
            raise stale
        comment.corrected_sentiment = correction.new_value  # model_sentiment stays as the model said it
    else:  # add_aspect: the segment the model missed
        aspect = session.scalar(select(Aspect).where(Aspect.name == correction.new_value))
        if aspect is None or any(g.aspect_id == aspect.id for g in comment.segments):
            raise stale
        position = max((g.position for g in comment.segments), default=-1) + 1
        # a human-made segment covers the whole comment and is fully trusted
        comment.segments.append(
            Segment(aspect=aspect, text=comment.text, sentiment=correction.new_sentiment, confidence=1.0, position=position)
        )

    comment.review_status = "corrected"
    correction.status = "approved"
    correction.reviewed_by = admin_id
    correction.reviewed_at = _now()
    session.flush()
    return correction


def reject_correction(
    session: Session, correction_id: int, admin_id: int, reject_reason: str | None = None
) -> Correction:
    _active_admin(session, admin_id, {"admin"})
    correction = _get_pending(session, correction_id)
    correction.status = "rejected"
    correction.reviewed_by = admin_id
    correction.reviewed_at = _now()
    correction.reject_reason = reject_reason
    session.flush()
    return correction


def effective_sentiment(comment: Comment) -> str:
    """Whole-comment sentiment used when there are no segments: the human fix, else the model's answer."""
    return comment.corrected_sentiment or comment.model_sentiment


def propose_comment_correction(
    session: Session,
    comment_id: int,
    field: str,
    new_value: str,
    proposed_by: int,
    reason: str | None = None,
    new_sentiment: str | None = None,
) -> Correction:
    """A fix that attaches to the whole comment, for comments the model gave no (or too few) segments.

    field = 'comment_sentiment': new_value is the right sentiment (only for a comment without segments)
    field = 'add_aspect':        new_value is the aspect the model missed, new_sentiment its sentiment
    """
    _active_admin(session, proposed_by, {"admin", "reviewer"})
    comment = session.get(Comment, comment_id)
    if comment is None:
        raise WorkflowError(f"comment {comment_id} not found")

    if field == "comment_sentiment":
        if new_value not in SENTIMENTS:
            raise WorkflowError(f"sentiment must be one of {SENTIMENTS}, got '{new_value}'")
        if comment.segments:
            raise WorkflowError("this comment has aspect segments: correct a segment instead")
        old_value, new_sentiment = effective_sentiment(comment), None
    elif field == "add_aspect":
        aspect = session.scalar(select(Aspect).where(Aspect.name == new_value))
        if aspect is None:
            raise WorkflowError(f"unknown aspect '{new_value}' (add it to the aspects table first)")
        if new_sentiment not in SENTIMENTS:
            raise WorkflowError(f"new_sentiment must be one of {SENTIMENTS}, got '{new_sentiment}'")
        if any(g.aspect_id == aspect.id for g in comment.segments):
            raise WorkflowError(f"this comment already has a segment about '{new_value}'")
        old_value = ""  # nothing existed before
    else:
        raise WorkflowError(f"cannot correct field '{field}' on a whole comment")

    if old_value == new_value:
        raise WorkflowError("new value equals the current value")

    correction = Correction(
        comment_id=comment_id,
        segment_id=None,
        field=field,
        old_value=old_value,
        new_value=new_value,
        new_sentiment=new_sentiment,
        reason=reason,
        proposed_by=proposed_by,
    )
    session.add(correction)
    session.flush()  # the partial unique indexes reject a 2nd identical pending proposal
    return correction


def confirm_comment(session: Session, comment_id: int, admin_id: int) -> Comment:
    """"The model was right": a reviewer checked the comment and nothing needs to change.

    Takes the comment out of the review queue (status 'confirmed') and records who did it.
    Nothing in the data changes, so no admin approval is needed.
    """
    _active_admin(session, admin_id, {"admin", "reviewer"})
    comment = session.get(Comment, comment_id, with_for_update=True)
    if comment is None:
        raise WorkflowError(f"comment {comment_id} not found")
    if comment.review_status != "needs_review":
        raise WorkflowError(f"comment {comment_id} is '{comment.review_status}', only comments waiting for review can be confirmed")
    waiting = session.scalar(
        select(func.count()).select_from(Correction).where(Correction.comment_id == comment_id, Correction.status == "pending")
    )
    if waiting:
        raise WorkflowError("this comment has a pending correction: approve or reject it first")

    comment.review_status = "confirmed"
    confirmation = session.get(CommentConfirmation, comment_id)
    if confirmation is None:
        session.add(CommentConfirmation(comment_id=comment_id, confirmed_by=admin_id))
    else:
        confirmation.confirmed_by, confirmation.confirmed_at = admin_id, _now()
    session.flush()
    return comment


def sample_for_audit(session: Session, n: int, admin_id: int) -> int:
    """Pull n random auto-accepted comments into the review queue to measure the model's real accuracy.

    They get the review reason 'audit_sample', so the result can be told apart from the
    comments the model itself flagged. Returns how many were pulled in.
    """
    _active_admin(session, admin_id, {"admin"})
    if not 1 <= n <= 500:
        raise WorkflowError("n must be between 1 and 500")
    reason = session.scalar(select(ReviewReason).where(ReviewReason.name == AUDIT_REASON))
    if reason is None:
        reason = ReviewReason(name=AUDIT_REASON)
        session.add(reason)
        session.flush()
    ids = list(
        session.scalars(
            select(Comment.id).where(Comment.review_status == "auto_accepted").order_by(func.random()).limit(n)
        )
    )
    for comment in session.scalars(select(Comment).where(Comment.id.in_(ids))):
        comment.review_status = "needs_review"
        comment.review_reasons.append(reason)
    session.flush()
    return len(ids)


def audit_summary(session: Session) -> dict:
    """How the audit sample turned out so far. agreement = confirmed / (confirmed + corrected)."""
    rows = session.execute(
        select(Comment.review_status, func.count())
        .join(CommentReviewReason, CommentReviewReason.comment_id == Comment.id)
        .join(ReviewReason, ReviewReason.id == CommentReviewReason.review_reason_id)
        .where(ReviewReason.name == AUDIT_REASON)
        .group_by(Comment.review_status)
    ).all()
    by_status = dict(rows)
    confirmed, corrected = by_status.get("confirmed", 0), by_status.get("corrected", 0)
    checked = confirmed + corrected
    return {
        "sampled": sum(by_status.values()),
        "waiting": by_status.get("needs_review", 0),
        "confirmed": confirmed,
        "corrected": corrected,
        "agreement": round(confirmed / checked, 4) if checked else None,
    }


def approved_corrections_waiting(session: Session) -> int:
    """The dashboard counter: approved corrections not yet used for retraining."""
    return session.scalar(
        select(func.count())
        .select_from(Correction)
        .where(Correction.status == "approved", Correction.used_for_training_at.is_(None))
    )


def retraining_ready(session: Session, threshold: int = RETRAIN_THRESHOLD) -> bool:
    return approved_corrections_waiting(session) >= threshold


def take_training_batch(session: Session, limit: int | None = None) -> list[Correction]:
    """Mark waiting approved corrections as used and return them (oldest first).

    Call this when a retraining run starts. Roll the transaction back if the run
    fails to start, and the corrections stay available.
    """
    query = (
        select(Correction)
        .where(Correction.status == "approved", Correction.used_for_training_at.is_(None))
        .order_by(Correction.id)
        .with_for_update(skip_locked=True)
    )
    if limit:
        query = query.limit(limit)
    batch = list(session.scalars(query))
    now = _now()
    for correction in batch:
        correction.used_for_training_at = now
    session.flush()
    return batch


# ---------------------------------------------------------------------------- issues
def _link_comments(session: Session, issue: Issue, comment_ids: list[int], added_by: int) -> int:
    """Link comments to an issue (already linked ones are skipped). Returns how many were added."""
    wanted = set(comment_ids)
    found = set(session.scalars(select(Comment.id).where(Comment.id.in_(wanted)))) if wanted else set()
    if found != wanted:
        raise WorkflowError(f"comment(s) {sorted(wanted - found)} not found")
    already = set(session.scalars(select(IssueComment.comment_id).where(IssueComment.issue_id == issue.id)))
    for comment_id in sorted(wanted - already):
        session.add(IssueComment(issue_id=issue.id, comment_id=comment_id, added_by=added_by))
    session.flush()
    return len(wanted - already)


def open_issue(
    session: Session,
    title: str,
    product_id: int,
    aspect_id: int,
    created_by: int,
    description: str | None = None,
    assigned_to: int | None = None,
    comment_ids: list[int] | None = None,
) -> Issue:
    _active_admin(session, created_by, {"admin", "handler"})
    if assigned_to is not None:
        _active_admin(session, assigned_to, {"admin", "handler"})
    if session.get(Product, product_id) is None:
        raise WorkflowError(f"product {product_id} not found")
    if session.get(Aspect, aspect_id) is None:
        raise WorkflowError(f"aspect {aspect_id} not found")
    issue = Issue(
        title=title.strip(),
        description=description,
        product_id=product_id,
        aspect_id=aspect_id,
        created_by=created_by,
        assigned_to=assigned_to,
        status="new",
    )
    issue.history.append(IssueStatusHistory(from_status=None, to_status="new", changed_by=created_by))
    session.add(issue)
    session.flush()
    if comment_ids:
        _link_comments(session, issue, comment_ids, created_by)
    return issue


def _get_issue(session: Session, issue_id: int) -> Issue:
    issue = session.get(Issue, issue_id, with_for_update=True)
    if issue is None:
        raise WorkflowError(f"issue {issue_id} not found")
    return issue


def update_issue(session: Session, issue_id: int, changed_by: int, **changes) -> Issue:
    """Edit title, description or owner. Pass only the fields to change; assigned_to=None unassigns."""
    _active_admin(session, changed_by, {"admin", "handler"})
    unknown = set(changes) - {"title", "description", "assigned_to"}
    if unknown:
        raise WorkflowError(f"cannot change {sorted(unknown)}")
    issue = _get_issue(session, issue_id)
    if "title" in changes:
        title = (changes["title"] or "").strip()
        if not title:
            raise WorkflowError("title cannot be empty")
        issue.title = title
    if "description" in changes:
        issue.description = changes["description"]
    if "assigned_to" in changes:
        if changes["assigned_to"] is not None:
            _active_admin(session, changes["assigned_to"], {"admin", "handler"})
        issue.assigned_to = changes["assigned_to"]
    session.flush()
    return issue


def add_issue_comments(session: Session, issue_id: int, comment_ids: list[int], added_by: int) -> int:
    """Group more complaints under an issue. Returns how many were newly linked."""
    _active_admin(session, added_by, {"admin", "handler"})
    return _link_comments(session, _get_issue(session, issue_id), comment_ids, added_by)


def remove_issue_comment(session: Session, issue_id: int, comment_id: int, removed_by: int) -> None:
    _active_admin(session, removed_by, {"admin", "handler"})
    _get_issue(session, issue_id)
    link = session.get(IssueComment, (issue_id, comment_id))
    if link is None:
        raise WorkflowError(f"comment {comment_id} not found in issue {issue_id}")
    session.delete(link)
    session.flush()


def change_issue_status(
    session: Session, issue_id: int, to_status: str, changed_by: int, note: str | None = None
) -> Issue:
    _active_admin(session, changed_by, {"admin", "handler"})
    issue = _get_issue(session, issue_id)
    if to_status not in ISSUE_TRANSITIONS.get(issue.status, set()):
        raise WorkflowError(f"cannot move issue from '{issue.status}' to '{to_status}'")

    now = _now()
    issue.history.append(
        IssueStatusHistory(from_status=issue.status, to_status=to_status, changed_by=changed_by, note=note)
    )
    issue.status = to_status
    if to_status == "action_taken":
        issue.action_taken_at = now
    if to_status == "resolved":
        issue.resolved_at = now
    elif issue.resolved_at is not None:  # reopened
        issue.resolved_at = None
    session.flush()
    return issue


# ---------------------------------------------------------------------------- alerts
def raise_alert(
    session: Session,
    type: str,
    title: str,
    severity: str = "medium",
    message: str | None = None,
    comment_id: int | None = None,
    product_id: int | None = None,
    aspect_id: int | None = None,
) -> Alert | None:
    """Create an alert unless an equivalent one already exists (safe to call repeatedly).

    Returns the new Alert, or None if it was a duplicate (same critical comment,
    or an already-open alert for the same type/product/aspect).
    """
    values = dict(
        type=type, title=title, severity=severity, message=message,
        comment_id=comment_id, product_id=product_id, aspect_id=aspect_id,
    )
    # Insert inside a savepoint so a duplicate does not poison the caller's transaction.
    try:
        with session.begin_nested():
            alert = Alert(**values)
            session.add(alert)
            session.flush()
        return alert
    except IntegrityError as exc:
        if _is_unique_violation(exc):
            return None  # same critical comment, or an alert already open for this target
        raise  # CHECK / FK violations are real bugs: let them surface


def _is_unique_violation(exc: IntegrityError) -> bool:
    orig = exc.orig
    return getattr(orig, "sqlstate", None) == "23505" or "UNIQUE constraint failed" in str(orig)


def _handle_alert(session: Session, alert_id: int, admin_id: int, new_status: str) -> Alert:
    _active_admin(session, admin_id, {"admin", "handler"})
    alert = session.get(Alert, alert_id, with_for_update=True)
    if alert is None:
        raise WorkflowError(f"alert {alert_id} not found")
    if alert.status != "open":
        raise WorkflowError(f"alert {alert_id} is already {alert.status}")
    alert.status = new_status
    alert.handled_by = admin_id
    alert.handled_at = _now()
    return alert


def acknowledge_alert(
    session: Session, alert_id: int, admin_id: int, issue_id: int | None = None
) -> Alert:
    """Acknowledge an alert, optionally linking the issue opened because of it."""
    alert = _handle_alert(session, alert_id, admin_id, "acknowledged")
    if issue_id is not None:
        if session.get(Issue, issue_id) is None:
            raise WorkflowError(f"issue {issue_id} not found")
        alert.issue_id = issue_id
    session.flush()
    return alert


def dismiss_alert(
    session: Session, alert_id: int, admin_id: int, reason: str | None = None
) -> Alert:
    alert = _handle_alert(session, alert_id, admin_id, "dismissed")
    alert.dismiss_reason = reason
    session.flush()
    return alert