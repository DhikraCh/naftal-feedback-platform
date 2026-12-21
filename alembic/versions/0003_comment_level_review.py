"""comment-level review: corrections on a whole comment, and "the model was right"

Revision ID: 0003
Revises: a82f61a6a83f

What changes:
  comments              + corrected_sentiment (a human fix for a comment with no segments)
                        + review_status accepts 'confirmed'
  view comment_overall  uses corrected_sentiment before model_sentiment when a comment has no segments
  corrections           + comment_id (filled from the segment for every existing row)
                        segment_id may now be NULL (comment-level fix)
                        + new_sentiment, field accepts 'comment_sentiment' and 'add_aspect'
  comment_confirmations new table: who confirmed that the model was right, and when
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "a82f61a6a83f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

VIEW_TEMPLATE = """
CREATE VIEW comment_overall AS
SELECT
    c.id AS comment_id,
    CASE
        WHEN MAX(CASE WHEN s.sentiment = 'pos' THEN 1 ELSE 0 END) = 1
         AND MAX(CASE WHEN s.sentiment = 'neg' THEN 1 ELSE 0 END) = 1 THEN 'mixed'
        WHEN MAX(CASE WHEN s.sentiment = 'neg' THEN 1 ELSE 0 END) = 1 THEN 'neg'
        WHEN MAX(CASE WHEN s.sentiment = 'pos' THEN 1 ELSE 0 END) = 1 THEN 'pos'
        WHEN MAX(CASE WHEN s.sentiment = 'neu' THEN 1 ELSE 0 END) = 1 THEN 'neu'
        ELSE {fallback}
    END AS overall_sentiment
FROM comments c
LEFT JOIN segments s ON s.comment_id = c.id
GROUP BY c.id, c.model_sentiment{group_extra}
"""
VIEW_NEW = VIEW_TEMPLATE.format(
    fallback="COALESCE(c.corrected_sentiment, c.model_sentiment)", group_extra=", c.corrected_sentiment"
)
VIEW_OLD = VIEW_TEMPLATE.format(fallback="c.model_sentiment", group_extra="")

STATUS_NEW = "review_status IN ('auto_accepted','needs_review','confirmed','corrected')"
STATUS_OLD = "review_status IN ('auto_accepted','needs_review','corrected')"
FIELD_NEW = "field IN ('sentiment', 'aspect', 'comment_sentiment', 'add_aspect')"
FIELD_OLD = "field IN ('sentiment', 'aspect')"


def upgrade() -> None:
    # ---- comments --------------------------------------------------------------------
    op.add_column("comments", sa.Column("corrected_sentiment", sa.String(length=3), nullable=True))
    op.create_check_constraint(
        op.f("ck_comments_corrected_sentiment_valid"),
        "comments",
        "corrected_sentiment IS NULL OR corrected_sentiment IN ('pos','neu','neg')",
    )
    op.drop_constraint(op.f("ck_comments_review_status_valid"), "comments", type_="check")
    op.create_check_constraint(op.f("ck_comments_review_status_valid"), "comments", STATUS_NEW)

    # the view reads the new column, so it is rebuilt
    op.execute("DROP VIEW comment_overall")
    op.execute(VIEW_NEW)

    # ---- corrections -----------------------------------------------------------------
    op.add_column("corrections", sa.Column("comment_id", sa.Integer(), nullable=True))
    op.execute(
        "UPDATE corrections SET comment_id = "
        "(SELECT s.comment_id FROM segments s WHERE s.id = corrections.segment_id)"
    )
    op.alter_column("corrections", "comment_id", nullable=False)
    op.create_foreign_key(
        op.f("fk_corrections_comment_id_comments"),
        "corrections", "comments", ["comment_id"], ["id"], ondelete="CASCADE",
    )
    op.create_index("ix_corrections_comment", "corrections", ["comment_id"])
    op.alter_column("corrections", "segment_id", nullable=True)
    op.add_column("corrections", sa.Column("new_sentiment", sa.String(length=3), nullable=True))

    op.drop_constraint(op.f("ck_corrections_ck_corrections_field"), "corrections", type_="check")
    op.create_check_constraint(op.f("ck_corrections_ck_corrections_field"), "corrections", FIELD_NEW)
    op.create_check_constraint(
        op.f("ck_corrections_ck_corrections_scope"),
        "corrections",
        "(field IN ('sentiment', 'aspect')) = (segment_id IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_corrections_ck_corrections_new_sentiment"),
        "corrections",
        "(field = 'add_aspect' AND new_sentiment IN ('pos', 'neu', 'neg')) OR "
        "(field <> 'add_aspect' AND new_sentiment IS NULL)",
    )
    op.create_index(
        "uq_corrections_one_pending_comment_sentiment", "corrections", ["comment_id"], unique=True,
        postgresql_where=sa.text("status = 'pending' AND field = 'comment_sentiment'"),
    )
    op.create_index(
        "uq_corrections_one_pending_add_aspect", "corrections", ["comment_id", "new_value"], unique=True,
        postgresql_where=sa.text("status = 'pending' AND field = 'add_aspect'"),
    )

    # ---- comment_confirmations -------------------------------------------------------
    op.create_table(
        "comment_confirmations",
        sa.Column("comment_id", sa.Integer(), nullable=False),
        sa.Column("confirmed_by", sa.Integer(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["comment_id"], ["comments.id"], name=op.f("fk_comment_confirmations_comment_id_comments"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["confirmed_by"], ["admins.id"], name=op.f("fk_comment_confirmations_confirmed_by_admins")),
        sa.PrimaryKeyConstraint("comment_id", name=op.f("pk_comment_confirmations")),
    )


def downgrade() -> None:
    # Comment-level data cannot exist in the old schema, so it is dropped (data loss, by design).
    op.drop_table("comment_confirmations")

    op.drop_index("uq_corrections_one_pending_add_aspect", table_name="corrections")
    op.drop_index("uq_corrections_one_pending_comment_sentiment", table_name="corrections")
    op.execute("DELETE FROM corrections WHERE segment_id IS NULL")
    op.drop_constraint(op.f("ck_corrections_ck_corrections_new_sentiment"), "corrections", type_="check")
    op.drop_constraint(op.f("ck_corrections_ck_corrections_scope"), "corrections", type_="check")
    op.drop_constraint(op.f("ck_corrections_ck_corrections_field"), "corrections", type_="check")
    op.create_check_constraint(op.f("ck_corrections_ck_corrections_field"), "corrections", FIELD_OLD)
    op.drop_column("corrections", "new_sentiment")
    op.alter_column("corrections", "segment_id", nullable=False)
    op.drop_index("ix_corrections_comment", table_name="corrections")
    op.drop_constraint(op.f("fk_corrections_comment_id_comments"), "corrections", type_="foreignkey")
    op.drop_column("corrections", "comment_id")

    op.execute("DROP VIEW comment_overall")
    op.execute(VIEW_OLD)
    # 'confirmed' comments go back to the queue; an unreadable-by-the-old-schema fix is lost
    op.execute("UPDATE comments SET review_status = 'needs_review' WHERE review_status = 'confirmed'")
    op.drop_constraint(op.f("ck_comments_review_status_valid"), "comments", type_="check")
    op.create_check_constraint(op.f("ck_comments_review_status_valid"), "comments", STATUS_OLD)
    op.drop_constraint(op.f("ck_comments_corrected_sentiment_valid"), "comments", type_="check")
    op.drop_column("comments", "corrected_sentiment")