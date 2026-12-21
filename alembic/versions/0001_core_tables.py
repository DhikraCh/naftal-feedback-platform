"""core tables

Revision ID: 0001
Revises: 
Create Date: 2026-12-19 11:22:31.453679
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0001'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('aspects',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_aspects')),
    sa.UniqueConstraint('name', name=op.f('uq_aspects_name'))
    )
    op.create_table('comments',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('external_id', sa.String(length=100), nullable=True),
    sa.Column('dedup_hash', sa.String(length=64), nullable=False),
    sa.Column('model_sentiment', sa.String(length=3), nullable=False),
    sa.Column('model_confidence', sa.Float(), nullable=False),
    sa.Column('review_status', sa.String(length=20), server_default='auto_accepted', nullable=False),
    sa.Column('commented_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('ingested_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
    sa.CheckConstraint("model_sentiment IN ('pos','neu','neg')", name=op.f('ck_comments_model_sentiment_valid')),
    sa.CheckConstraint("review_status IN ('auto_accepted','needs_review','corrected')", name=op.f('ck_comments_review_status_valid')),
    sa.CheckConstraint('length(text) > 0', name=op.f('ck_comments_text_not_empty')),
    sa.CheckConstraint('model_confidence BETWEEN 0 AND 1', name=op.f('ck_comments_model_confidence_range')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_comments')),
    sa.UniqueConstraint('dedup_hash', name=op.f('uq_comments_dedup_hash'))
    )
    op.create_index('ix_comments_commented_at', 'comments', ['commented_at'], unique=False)
    op.create_index('ix_comments_review_status', 'comments', ['review_status'], unique=False)
    op.create_table('products',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=150), nullable=False),
    sa.Column('family', sa.String(length=100), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_products')),
    sa.UniqueConstraint('name', name=op.f('uq_products_name'))
    )
    op.create_table('review_reasons',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_review_reasons')),
    sa.UniqueConstraint('name', name=op.f('uq_review_reasons_name'))
    )
    op.create_table('comment_products',
    sa.Column('comment_id', sa.Integer(), nullable=False),
    sa.Column('product_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['comment_id'], ['comments.id'], name=op.f('fk_comment_products_comment_id_comments'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], name=op.f('fk_comment_products_product_id_products')),
    sa.PrimaryKeyConstraint('comment_id', 'product_id', name=op.f('pk_comment_products'))
    )
    op.create_index(op.f('ix_comment_products_product_id'), 'comment_products', ['product_id'], unique=False)
    op.create_table('comment_review_reasons',
    sa.Column('comment_id', sa.Integer(), nullable=False),
    sa.Column('review_reason_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['comment_id'], ['comments.id'], name=op.f('fk_comment_review_reasons_comment_id_comments'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['review_reason_id'], ['review_reasons.id'], name=op.f('fk_comment_review_reasons_review_reason_id_review_reasons')),
    sa.PrimaryKeyConstraint('comment_id', 'review_reason_id', name=op.f('pk_comment_review_reasons'))
    )
    op.create_index(op.f('ix_comment_review_reasons_review_reason_id'), 'comment_review_reasons', ['review_reason_id'], unique=False)
    op.create_table('segments',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('comment_id', sa.Integer(), nullable=False),
    sa.Column('aspect_id', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('sentiment', sa.String(length=3), nullable=False),
    sa.Column('confidence', sa.Float(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.CheckConstraint("sentiment IN ('pos','neu','neg')", name=op.f('ck_segments_sentiment_valid')),
    sa.CheckConstraint('confidence BETWEEN 0 AND 1', name=op.f('ck_segments_confidence_range')),
    sa.ForeignKeyConstraint(['aspect_id'], ['aspects.id'], name=op.f('fk_segments_aspect_id_aspects')),
    sa.ForeignKeyConstraint(['comment_id'], ['comments.id'], name=op.f('fk_segments_comment_id_comments'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_segments'))
    )
    op.create_index(op.f('ix_segments_aspect_id'), 'segments', ['aspect_id'], unique=False)
    op.create_index(op.f('ix_segments_comment_id'), 'segments', ['comment_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_segments_comment_id'), table_name='segments')
    op.drop_index(op.f('ix_segments_aspect_id'), table_name='segments')
    op.drop_table('segments')
    op.drop_index(op.f('ix_comment_review_reasons_review_reason_id'), table_name='comment_review_reasons')
    op.drop_table('comment_review_reasons')
    op.drop_index(op.f('ix_comment_products_product_id'), table_name='comment_products')
    op.drop_table('comment_products')
    op.drop_table('review_reasons')
    op.drop_table('products')
    op.drop_index('ix_comments_review_status', table_name='comments')
    op.drop_index('ix_comments_commented_at', table_name='comments')
    op.drop_table('comments')
    op.drop_table('aspects')