"""issue_comments: the complaints an admin grouped under an issue

Revision ID: 0004
Revises: 0003
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, Sequence[str], None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "issue_comments",
        sa.Column("issue_id", sa.Integer(), nullable=False),
        sa.Column("comment_id", sa.Integer(), nullable=False),
        sa.Column("added_by", sa.Integer(), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["issue_id"], ["issues.id"], name=op.f("fk_issue_comments_issue_id_issues"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["comment_id"], ["comments.id"], name=op.f("fk_issue_comments_comment_id_comments"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["added_by"], ["admins.id"], name=op.f("fk_issue_comments_added_by_admins")),
        sa.PrimaryKeyConstraint("issue_id", "comment_id", name=op.f("pk_issue_comments")),
    )
    op.create_index(op.f("ix_issue_comments_comment_id"), "issue_comments", ["comment_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_issue_comments_comment_id"), table_name="issue_comments")
    op.drop_table("issue_comments")