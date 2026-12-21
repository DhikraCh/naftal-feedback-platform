"""Turn one pipeline output (JSON dict) into rows. Idempotent and all-or-nothing."""
import hashlib
import unicodedata
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Aspect, Comment, Product, ReviewReason, Segment


def _normalize_text(text: str) -> str:
    """Same comment => same string, whatever the spacing or letter case."""
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def compute_dedup_hash(
    text: str, commented_at: Optional[datetime] = None, external_id: Optional[str] = None
) -> str:
    """Identity of a submission: WHAT was written, WHEN the customer wrote it, and the source's own id.

    The time the platform received it is NOT used: re-importing the same file tomorrow
    would give every comment a new "received" time and nothing would be detected as duplicate.
    """
    when = ""
    if commented_at is not None:
        if commented_at.tzinfo is None:
            commented_at = commented_at.replace(tzinfo=timezone.utc)
        when = commented_at.astimezone(timezone.utc).isoformat()
    parts = [_normalize_text(text), when, (external_id or "").strip()]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def _get_or_create(session: Session, model, name: str, **extra):
    """Return the row of `model` with this name, creating it if it doesn't exist yet."""
    obj = session.scalar(select(model).where(model.name == name))
    if obj is None:
        obj = model(name=name, **extra)
        session.add(obj)
        session.flush()  # assigns obj.id without committing
    return obj


def ingest_prediction(
    session: Session,
    payload: dict,
    commented_at: Optional[datetime] = None,
    external_id: Optional[str] = None,
) -> tuple[Comment, bool]:
    """Store one pipeline output. Returns (comment, created).

    If the same submission was already stored (same dedup hash), nothing is written and
    the existing comment is returned with created=False. So re-running an import is safe.

    Expected keys: comment, model_sentiment, confidence, segments[], products[],
    needs_review, review_reasons[]. The pipeline's "sentiment" ("mixed" etc.) is
    deliberately ignored: it is derived from the segments by the view comment_overall.

    The caller commits or rolls back (use `with session.begin():`), so a failure halfway
    leaves nothing behind.
    """
    dedup_hash = compute_dedup_hash(payload["comment"], commented_at, external_id)
    existing = session.scalar(select(Comment).where(Comment.dedup_hash == dedup_hash))
    if existing is not None:
        return existing, False

    needs_review = bool(payload.get("needs_review", False))
    comment = Comment(
        text=payload["comment"],
        external_id=external_id,
        dedup_hash=dedup_hash,
        model_sentiment=payload["model_sentiment"],
        model_confidence=payload["confidence"],
        review_status="needs_review" if needs_review else "auto_accepted",
        commented_at=commented_at,
    )
    session.add(comment)  # add first so lookups below never autoflush a half-built comment

    for i, seg in enumerate(payload.get("segments", [])):
        aspect = _get_or_create(session, Aspect, seg["aspect"].strip().lower())
        comment.segments.append(
            Segment(
                aspect=aspect,
                text=seg["text"],
                sentiment=seg["sentiment"],
                confidence=seg["confidence"],
                position=i,
            )
        )

    # dict.fromkeys removes duplicates while keeping order (a product is linked once per comment)
    for name in dict.fromkeys(n.strip() for n in payload.get("products", [])):
        comment.products.append(_get_or_create(session, Product, name))

    for reason in dict.fromkeys(r.strip().lower() for r in payload.get("review_reasons", [])):
        comment.review_reasons.append(_get_or_create(session, ReviewReason, reason))

    session.flush()
    return comment, True