"""Admin layer: admins, corrections, issues (+ status history), alerts.

Design choices:
- Status/role/type columns are TEXT + CHECK constraints (not PostgreSQL ENUMs):
  adding a value later is a one-line constraint change, not an ALTER TYPE.
- Every timestamp is timezone-aware and set by the database.
- Rules that must never be broken (valid status, consistent review fields,
  no duplicate open alert) live in the database; the *workflow* (who may do
  what, allowed status transitions) lives in app/services/admin.py.
"""
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models import Base

ADMIN_ROLES = ("admin", "reviewer", "handler")
# Segment-level fixes (need a segment_id) and comment-level fixes (segment_id stays NULL):
#   sentiment / aspect  -> change one existing segment
#   comment_sentiment   -> change the whole-comment sentiment of a comment that has no segments
#   add_aspect          -> add a segment the model missed (new_value = aspect, new_sentiment = its sentiment)
SEGMENT_FIELDS = ("sentiment", "aspect")
COMMENT_FIELDS = ("comment_sentiment", "add_aspect")
CORRECTION_FIELDS = SEGMENT_FIELDS + COMMENT_FIELDS
CORRECTION_STATUSES = ("pending", "approved", "rejected")
ISSUE_STATUSES = ("new", "under_investigation", "action_taken", "resolved")
SENTIMENT_VALUES = ("pos", "neu", "neg")
ALERT_TYPES = ("critical_incident", "trend_spike", "recurring_complaint")
ALERT_SEVERITIES = ("low", "medium", "high", "critical")
ALERT_STATUSES = ("open", "acknowledged", "dismissed")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Admin(Base):
    """A person who works in the dashboard.

    role: 'reviewer' proposes corrections, 'handler' owns issues,
          'admin' can do everything and is the only one who approves corrections.
    """

    __tablename__ = "admins"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="reviewer")
    is_active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint(_in("role", ADMIN_ROLES), name="ck_admins_role"),
        # case-insensitive unique email
        Index("uq_admins_email_lower", text("lower(email)"), unique=True),
    )


class Correction(Base):
    """One human fix to a segment (segment_id set) or to a whole comment (segment_id NULL).

    Old and new value are kept forever. comment_id is always set, so every correction
    can be found from its comment, whatever its kind.
    """

    __tablename__ = "corrections"

    id: Mapped[int] = mapped_column(primary_key=True)
    comment_id: Mapped[int] = mapped_column(ForeignKey("comments.id", ondelete="CASCADE"))
    segment_id: Mapped[int | None] = mapped_column(ForeignKey("segments.id", ondelete="CASCADE"))
    field: Mapped[str] = mapped_column(String(20))
    old_value: Mapped[str] = mapped_column(Text)
    new_value: Mapped[str] = mapped_column(Text)
    # Only for field = 'add_aspect': the sentiment of the segment that will be created.
    new_sentiment: Mapped[str | None] = mapped_column(String(3))
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")

    proposed_by: Mapped[int] = mapped_column(ForeignKey("admins.id"))
    proposed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("admins.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reject_reason: Mapped[str | None] = mapped_column(Text)

    # Set when the correction has been included in a retraining run.
    # "100 approved corrections" counter = approved AND used_for_training_at IS NULL.
    used_for_training_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(_in("field", CORRECTION_FIELDS), name="ck_corrections_field"),
        CheckConstraint(_in("status", CORRECTION_STATUSES), name="ck_corrections_status"),
        CheckConstraint("old_value <> new_value", name="ck_corrections_value_changed"),
        # pending <=> not reviewed yet; approved/rejected <=> reviewer and time recorded
        CheckConstraint(
            "(status = 'pending' AND reviewed_by IS NULL AND reviewed_at IS NULL) OR "
            "(status <> 'pending' AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)",
            name="ck_corrections_review_consistent",
        ),
        CheckConstraint(
            "used_for_training_at IS NULL OR status = 'approved'",
            name="ck_corrections_training_only_approved",
        ),
        # a segment fix has a segment; a comment-level fix has none
        CheckConstraint(
            f"({_in('field', SEGMENT_FIELDS)}) = (segment_id IS NOT NULL)",
            name="ck_corrections_scope",
        ),
        # add_aspect carries the new segment's sentiment; no other kind does
        CheckConstraint(
            f"(field = 'add_aspect' AND {_in('new_sentiment', SENTIMENT_VALUES)}) OR "
            "(field <> 'add_aspect' AND new_sentiment IS NULL)",
            name="ck_corrections_new_sentiment",
        ),
        # only one pending proposal per segment field at a time
        Index(
            "uq_corrections_one_pending",
            "segment_id",
            "field",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
        # ... and the same for comment-level fixes (NULL segment_ids never collide in the index above)
        Index(
            "uq_corrections_one_pending_comment_sentiment",
            "comment_id",
            unique=True,
            postgresql_where=text("status = 'pending' AND field = 'comment_sentiment'"),
            sqlite_where=text("status = 'pending' AND field = 'comment_sentiment'"),
        ),
        Index(
            "uq_corrections_one_pending_add_aspect",
            "comment_id",
            "new_value",
            unique=True,
            postgresql_where=text("status = 'pending' AND field = 'add_aspect'"),
            sqlite_where=text("status = 'pending' AND field = 'add_aspect'"),
        ),
        Index("ix_corrections_comment", "comment_id"),
        # fast retraining counter
        Index(
            "ix_corrections_ready_for_training",
            "id",
            postgresql_where=text("status = 'approved' AND used_for_training_at IS NULL"),
            sqlite_where=text("status = 'approved' AND used_for_training_at IS NULL"),
        ),
        Index("ix_corrections_segment", "segment_id"),
        Index("ix_corrections_status", "status"),
    )


class Issue(Base):
    """A tracked problem for one product + aspect: New -> Under Investigation -> Action Taken -> Resolved."""

    __tablename__ = "issues"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    aspect_id: Mapped[int] = mapped_column(ForeignKey("aspects.id"))
    status: Mapped[str] = mapped_column(String(30), default="new", server_default="new")
    assigned_to: Mapped[int | None] = mapped_column(ForeignKey("admins.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("admins.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    # filled when status becomes action_taken / resolved; used for the
    # before/after complaint-rate comparison later
    action_taken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    history: Mapped[list["IssueStatusHistory"]] = relationship(
        back_populates="issue", order_by="IssueStatusHistory.id", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(_in("status", ISSUE_STATUSES), name="ck_issues_status"),
        CheckConstraint(
            "(status = 'resolved') = (resolved_at IS NOT NULL)", name="ck_issues_resolved_at"
        ),
        Index("ix_issues_status", "status"),
        Index("ix_issues_product_aspect", "product_id", "aspect_id"),
        Index("ix_issues_assigned_to", "assigned_to"),
    )


class IssueStatusHistory(Base):
    """Append-only log: one row per status change (the first row has from_status NULL)."""

    __tablename__ = "issue_status_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"))
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str] = mapped_column(String(30))
    changed_by: Mapped[int] = mapped_column(ForeignKey("admins.id"))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    note: Mapped[str | None] = mapped_column(Text)

    issue: Mapped[Issue] = relationship(back_populates="history")

    __table_args__ = (
        CheckConstraint(_in("to_status", ISSUE_STATUSES), name="ck_history_to_status"),
        CheckConstraint(
            "from_status IS NULL OR " + _in("from_status", ISSUE_STATUSES),
            name="ck_history_from_status",
        ),
        CheckConstraint("from_status IS NULL OR from_status <> to_status", name="ck_history_changed"),
        Index("ix_issue_history_issue", "issue_id", "changed_at"),
    )


class Alert(Base):
    """Critical incident, trend spike or recurring complaint, with acknowledge / dismiss flow."""

    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String(30))
    severity: Mapped[str] = mapped_column(String(10), default="medium", server_default="medium")
    title: Mapped[str] = mapped_column(String(255))
    message: Mapped[str | None] = mapped_column(Text)  # later: LLM-written summary / recommendation

    comment_id: Mapped[int | None] = mapped_column(ForeignKey("comments.id", ondelete="SET NULL"))
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"))
    aspect_id: Mapped[int | None] = mapped_column(ForeignKey("aspects.id"))
    issue_id: Mapped[int | None] = mapped_column(ForeignKey("issues.id", ondelete="SET NULL"))

    status: Mapped[str] = mapped_column(String(20), default="open", server_default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    handled_by: Mapped[int | None] = mapped_column(ForeignKey("admins.id"))
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismiss_reason: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(_in("type", ALERT_TYPES), name="ck_alerts_type"),
        CheckConstraint(_in("severity", ALERT_SEVERITIES), name="ck_alerts_severity"),
        CheckConstraint(_in("status", ALERT_STATUSES), name="ck_alerts_status"),
        CheckConstraint(
            "(status = 'open' AND handled_by IS NULL AND handled_at IS NULL) OR "
            "(status <> 'open' AND handled_by IS NOT NULL AND handled_at IS NOT NULL)",
            name="ck_alerts_handled_consistent",
        ),
        CheckConstraint(
            "type <> 'critical_incident' OR comment_id IS NOT NULL",
            name="ck_alerts_incident_has_comment",
        ),
        CheckConstraint(
            "type = 'critical_incident' OR (product_id IS NOT NULL OR aspect_id IS NOT NULL)",
            name="ck_alerts_trend_has_target",
        ),
        # one critical alert per comment, ever (makes re-running the detector safe)
        Index(
            "uq_alerts_one_per_comment",
            "type",
            "comment_id",
            unique=True,
            postgresql_where=text("comment_id IS NOT NULL"),
            sqlite_where=text("comment_id IS NOT NULL"),
        ),
        # one OPEN trend/recurring alert per (type, product, aspect)
        Index(
            "uq_alerts_one_open_per_target",
            "type",
            text("coalesce(product_id, 0)"),
            text("coalesce(aspect_id, 0)"),
            unique=True,
            postgresql_where=text("status = 'open' AND type <> 'critical_incident'"),
            sqlite_where=text("status = 'open' AND type <> 'critical_incident'"),
        ),
        Index(
            "ix_alerts_open_by_severity",
            "severity",
            "created_at",
            postgresql_where=text("status = 'open'"),
            sqlite_where=text("status = 'open'"),
        ),
    )

class CommentConfirmation(Base):
    """A reviewer looked at a comment and said: the model's answer is right (nothing to change).

    One row per comment. It is a verified label just like an approved correction, and it
    records who confirmed it and when. The comment's review_status becomes 'confirmed'.
    """

    __tablename__ = "comment_confirmations"

    comment_id: Mapped[int] = mapped_column(ForeignKey("comments.id", ondelete="CASCADE"), primary_key=True)
    confirmed_by: Mapped[int] = mapped_column(ForeignKey("admins.id"))
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IssueComment(Base):
    """Junction: which comments an admin grouped under an issue (many-to-many)."""

    __tablename__ = "issue_comments"

    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), primary_key=True)
    comment_id: Mapped[int] = mapped_column(
        ForeignKey("comments.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    added_by: Mapped[int] = mapped_column(ForeignKey("admins.id"))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())