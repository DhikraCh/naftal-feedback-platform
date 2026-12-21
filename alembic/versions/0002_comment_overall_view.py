"""view comment_overall: derive the overall sentiment ("mixed" included) from the segments

Revision ID: 0002
Revises: 0001
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0002"
down_revision: Union[str, Sequence[str], None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Rule (change it here later, no data to migrate):
#   has a pos segment AND a neg segment  -> mixed
#   otherwise any neg -> neg, else any pos -> pos, else any neu -> neu
#   no segments at all -> the model's whole-comment sentiment
VIEW_SQL = """
CREATE VIEW comment_overall AS
SELECT
    c.id AS comment_id,
    CASE
        WHEN MAX(CASE WHEN s.sentiment = 'pos' THEN 1 ELSE 0 END) = 1
         AND MAX(CASE WHEN s.sentiment = 'neg' THEN 1 ELSE 0 END) = 1 THEN 'mixed'
        WHEN MAX(CASE WHEN s.sentiment = 'neg' THEN 1 ELSE 0 END) = 1 THEN 'neg'
        WHEN MAX(CASE WHEN s.sentiment = 'pos' THEN 1 ELSE 0 END) = 1 THEN 'pos'
        WHEN MAX(CASE WHEN s.sentiment = 'neu' THEN 1 ELSE 0 END) = 1 THEN 'neu'
        ELSE c.model_sentiment
    END AS overall_sentiment
FROM comments c
LEFT JOIN segments s ON s.comment_id = c.id
GROUP BY c.id, c.model_sentiment
"""


def upgrade() -> None:
    op.execute(VIEW_SQL)


def downgrade() -> None:
    op.execute("DROP VIEW comment_overall")