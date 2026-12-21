"""Response shapes. They also produce the interactive docs at /docs."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

Sentiment = Literal["pos", "neu", "neg"]
Overall = Literal["pos", "neu", "neg", "mixed"]


class SentimentCounts(BaseModel):
    pos: int = 0
    neu: int = 0
    neg: int = 0
    mixed: int = 0


class Overview(BaseModel):
    total_comments: int
    auto_accepted: int
    needs_review: int
    confirmed: int  # a reviewer checked them: "the model was right"
    corrected: int
    sentiment: SentimentCounts
    avg_confidence: Optional[float]
    undated_comments: int  # no commented_at: the time charts cannot place them
    first_comment_at: Optional[datetime]
    last_comment_at: Optional[datetime]
    pending_corrections: int
    approved_waiting_retraining: int
    retrain_threshold: int
    open_alerts: int
    open_issues: int


class SentimentBreakdown(BaseModel):
    overall: SentimentCounts  # derived from segments, "mixed" included
    model: SentimentCounts  # the model's raw whole-comment answer (never "mixed")
    segments: SentimentCounts  # one count per aspect segment


class AspectSentimentRow(BaseModel):
    aspect: str
    pos: int
    neu: int
    neg: int
    total: int


class ProductRow(BaseModel):
    id: int
    name: str
    family: Optional[str]
    total: int
    pos: int
    neu: int
    neg: int
    mixed: int


class ProductsOut(BaseModel):
    items: list[ProductRow]
    comments_without_product: int


class TimelinePoint(BaseModel):
    period: str  # YYYY-MM-DD (first day of the day / week / month)
    pos: int
    neu: int
    neg: int
    mixed: int
    total: int


class TimelineOut(BaseModel):
    basis: Literal["commented", "ingested"]
    granularity: Literal["day", "week", "month"]
    points: list[TimelinePoint]
    undated_comments: int


class AspectTag(BaseModel):
    aspect: str
    sentiment: Sentiment


class CorrectionOut(BaseModel):
    id: int
    segment_id: Optional[int]  # None for a fix on the whole comment
    comment_id: int
    field: str
    old_value: str
    new_value: str
    new_sentiment: Optional[str] = None  # only for field = add_aspect
    reason: Optional[str]
    status: str
    proposed_by: int
    proposed_by_name: str
    proposed_at: datetime
    reviewed_by: Optional[int]
    reviewed_at: Optional[datetime]
    reject_reason: Optional[str]
    segment_text: Optional[str]  # None for a fix on the whole comment
    comment_text: str


class SegmentOut(BaseModel):
    id: int
    aspect: str
    text: str
    sentiment: Sentiment
    confidence: float
    position: int
    corrections: list[CorrectionOut] = []


class CommentRow(BaseModel):
    id: int
    text: str
    overall_sentiment: Overall
    model_sentiment: Sentiment
    model_confidence: float
    review_status: str
    commented_at: Optional[datetime]
    ingested_at: datetime
    products: list[str]
    aspects: list[AspectTag]
    review_reasons: list[str]


class CommentPage(BaseModel):
    items: list[CommentRow]
    total: int
    page: int
    page_size: int
    pages: int


class CommentDetail(CommentRow):
    segments: list[SegmentOut]
    comment_corrections: list[CorrectionOut] = []  # fixes on the whole comment (no segment)
    confirmed_by_name: Optional[str] = None
    confirmed_at: Optional[datetime] = None


class NamedItem(BaseModel):
    id: int
    name: str


class ProductItem(NamedItem):
    family: Optional[str]


class Meta(BaseModel):
    aspects: list[NamedItem]
    products: list[ProductItem]
    review_reasons: list[NamedItem]
    sentiments: list[str]
    overall_sentiments: list[str]


class AdminOut(BaseModel):
    id: int
    email: str
    full_name: str
    role: str


class CorrectionIn(BaseModel):
    """segment_id for 'sentiment' / 'aspect'; comment_id for 'comment_sentiment' / 'add_aspect'."""

    segment_id: Optional[int] = None
    comment_id: Optional[int] = None
    field: Literal["sentiment", "aspect", "comment_sentiment", "add_aspect"]
    new_value: str = Field(min_length=1, max_length=100)
    new_sentiment: Optional[Sentiment] = None  # required for add_aspect
    reason: Optional[str] = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _right_target(self):
        if self.field in ("sentiment", "aspect") and self.segment_id is None:
            raise ValueError(f"'{self.field}' needs segment_id")
        if self.field in ("comment_sentiment", "add_aspect") and self.comment_id is None:
            raise ValueError(f"'{self.field}' needs comment_id")
        if self.field == "add_aspect" and self.new_sentiment is None:
            raise ValueError("'add_aspect' needs new_sentiment")
        return self


class RejectIn(BaseModel):
    reject_reason: Optional[str] = Field(default=None, max_length=1000)


class CorrectionPage(BaseModel):
    items: list[CorrectionOut]
    total: int


# ------------------------------------------------------------------ review: audit sample
class AuditSampleIn(BaseModel):
    n: int = Field(default=100, ge=1, le=500)


class AuditSampleOut(BaseModel):
    pulled_in: int


class AuditSummary(BaseModel):
    sampled: int
    waiting: int
    confirmed: int
    corrected: int
    agreement: Optional[float]  # confirmed / (confirmed + corrected), None until one is checked


# ------------------------------------------------------------------------------- issues
IssueStatus = Literal["new", "under_investigation", "action_taken", "resolved"]


class IssueRow(BaseModel):
    id: int
    title: str
    status: IssueStatus
    product_id: int
    product: str
    aspect_id: int
    aspect: str
    assigned_to: Optional[int]
    assigned_to_name: Optional[str]
    comment_count: int
    created_at: datetime
    updated_at: datetime
    resolved_at: Optional[datetime]


class IssuePage(BaseModel):
    items: list[IssueRow]
    total: int


class IssueHistoryOut(BaseModel):
    from_status: Optional[str]
    to_status: str
    changed_by_name: str
    changed_at: datetime
    note: Optional[str]


class IssueCommentOut(BaseModel):
    id: int
    text: str
    overall_sentiment: Overall
    commented_at: Optional[datetime]
    ingested_at: datetime
    added_at: datetime


class IssueDetail(IssueRow):
    description: Optional[str]
    created_by_name: str
    action_taken_at: Optional[datetime]
    allowed_next: list[str]  # the statuses this issue may move to right now
    comments: list[IssueCommentOut]
    history: list[IssueHistoryOut]


class IssueIn(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: Optional[str] = Field(default=None, max_length=5000)
    product_id: int
    aspect_id: int
    assigned_to: Optional[int] = None
    comment_ids: list[int] = Field(default_factory=list, max_length=500)


class IssuePatch(BaseModel):
    """Send only the fields to change. assigned_to = null means unassign."""

    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = Field(default=None, max_length=5000)
    assigned_to: Optional[int] = None


class IssueStatusIn(BaseModel):
    to_status: IssueStatus
    note: Optional[str] = Field(default=None, max_length=1000)


class IssueCommentsIn(BaseModel):
    comment_ids: list[int] = Field(min_length=1, max_length=500)


class IssueCandidate(BaseModel):
    id: int
    text: str
    overall_sentiment: Overall
    commented_at: Optional[datetime]
    ingested_at: datetime


# ------------------------------------------------------------------------------- alerts
class AlertOut(BaseModel):
    id: int
    type: str
    severity: str
    title: str
    message: Optional[str]
    status: Literal["open", "acknowledged", "dismissed"]
    created_at: datetime
    comment_id: Optional[int]
    comment_text: Optional[str]
    product_id: Optional[int]
    product: Optional[str]
    aspect_id: Optional[int]
    aspect: Optional[str]
    issue_id: Optional[int]
    issue_title: Optional[str]
    handled_by_name: Optional[str]
    handled_at: Optional[datetime]
    dismiss_reason: Optional[str]


class AlertPage(BaseModel):
    items: list[AlertOut]
    total: int


class AlertAckIn(BaseModel):
    issue_id: Optional[int] = None  # link the issue opened because of this alert


class AlertDismissIn(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=1000)