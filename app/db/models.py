"""Core layer of the schema: comments, segments, aspects, products, review reasons.

Design rules:
  * every fact is stored once; "mixed" is NOT stored, it is derived (view comment_overall)
  * every table has a primary key; relationships are expressed with foreign keys
  * many-to-many relationships use a junction table
  * CHECK / UNIQUE / NOT NULL constraints make the database itself reject bad data
  * a comment is identified by a dedup_hash, so re-importing the same file never duplicates it
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Explicit constraint names let Alembic create/drop constraints reliably.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Comment(Base):
    """One customer comment, as received, plus the model's whole-comment prediction."""

    __tablename__ = "comments"
    __table_args__ = (
        CheckConstraint("length(text) > 0", name="text_not_empty"),
        CheckConstraint("model_sentiment IN ('pos','neu','neg')", name="model_sentiment_valid"),
        CheckConstraint("model_confidence BETWEEN 0 AND 1", name="model_confidence_range"),
        CheckConstraint(
            "corrected_sentiment IS NULL OR corrected_sentiment IN ('pos','neu','neg')",
            name="corrected_sentiment_valid",
        ),
        CheckConstraint(
            "review_status IN ('auto_accepted','needs_review','confirmed','corrected')",
            name="review_status_valid",
        ),
        Index("ix_comments_commented_at", "commented_at"),  # trend detection: time ranges
        Index("ix_comments_review_status", "review_status"),  # admin queue: "show needs_review"
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # Optional id given by the source system (e.g. a column in the CSV). Part of the dedup key.
    external_id: Mapped[Optional[str]] = mapped_column(String(100))
    # SHA-256 of (normalized text, commented_at, external_id). Same submission => same hash.
    # Computed in app/services/ingest.py. UNIQUE: the database refuses duplicates.
    dedup_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    # The model's raw answer on the whole comment (the pipeline's "model_sentiment").
    model_sentiment: Mapped[str] = mapped_column(String(3), nullable=False)
    model_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    # A human's fix to the whole-comment sentiment (only used when the comment has no segments).
    # The model's own answer stays untouched in model_sentiment.
    corrected_sentiment: Mapped[Optional[str]] = mapped_column(String(3))
    review_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="auto_accepted", server_default="auto_accepted"
    )
    # When the customer wrote it (used by trend detection). Unknown for many imports.
    commented_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # When the platform received it (audit only; never used for deduplication).
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    segments: Mapped[list["Segment"]] = relationship(
        back_populates="comment",
        cascade="all, delete-orphan",
        order_by="Segment.position",
    )
    products: Mapped[list["Product"]] = relationship(
        secondary="comment_products", back_populates="comments"
    )
    review_reasons: Mapped[list["ReviewReason"]] = relationship(
        secondary="comment_review_reasons", back_populates="comments"
    )


class Aspect(Base):
    """Lookup table: price, service, quality, availability, ..."""

    __tablename__ = "aspects"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)

    segments: Mapped[list["Segment"]] = relationship(back_populates="aspect")


class Segment(Base):
    """The part of a comment about one aspect, with its own sentiment and confidence."""

    __tablename__ = "segments"
    __table_args__ = (
        CheckConstraint("sentiment IN ('pos','neu','neg')", name="sentiment_valid"),
        CheckConstraint("confidence BETWEEN 0 AND 1", name="confidence_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    comment_id: Mapped[int] = mapped_column(
        ForeignKey("comments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    aspect_id: Mapped[int] = mapped_column(ForeignKey("aspects.id"), nullable=False, index=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    sentiment: Mapped[str] = mapped_column(String(3), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    comment: Mapped["Comment"] = relationship(back_populates="segments")
    aspect: Mapped["Aspect"] = relationship(back_populates="segments")


class Product(Base):
    """Naftal catalog item (B13, Naftilia, ...). `family` groups them (butane, lubricants, tires...)."""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    family: Mapped[Optional[str]] = mapped_column(String(100))

    comments: Mapped[list["Comment"]] = relationship(
        secondary="comment_products", back_populates="products"
    )


class CommentProduct(Base):
    """Junction: which products a comment mentions (many-to-many)."""

    __tablename__ = "comment_products"

    comment_id: Mapped[int] = mapped_column(
        ForeignKey("comments.id", ondelete="CASCADE"), primary_key=True
    )
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), primary_key=True, index=True)


class ReviewReason(Base):
    """Lookup table: low_confidence, confident_neutral, ..."""

    __tablename__ = "review_reasons"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)

    comments: Mapped[list["Comment"]] = relationship(
        secondary="comment_review_reasons", back_populates="review_reasons"
    )


class CommentReviewReason(Base):
    """Junction: why a comment was flagged for review (many-to-many)."""

    __tablename__ = "comment_review_reasons"

    comment_id: Mapped[int] = mapped_column(
        ForeignKey("comments.id", ondelete="CASCADE"), primary_key=True
    )
    review_reason_id: Mapped[int] = mapped_column(
        ForeignKey("review_reasons.id"), primary_key=True, index=True
    )