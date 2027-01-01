"""Preserve unmigrated legacy personal vocabulary as separate values."""
from alembic import op
import sqlalchemy as sa

revision = "0002_legacy_vocab"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(sa.text("""
        INSERT INTO vocab_translations
            (item_id, target_lang, translation_lang, kind, translation,
             source, trust, surface, reading, context, book_id, created_at)
        SELECT v.id, CASE WHEN v.lang = 'ru' THEN 'en' ELSE 'ru' END,
               NULL, 'legacy', v.translation, NULL, NULL,
               v.surface, v.reading, v.context, v.book_id, v.created_at
        FROM vocab_items AS v
        WHERE NOT EXISTS (
            SELECT 1 FROM vocab_translations AS t WHERE t.item_id = v.id
        )
        ON CONFLICT (item_id, target_lang) DO NOTHING
    """))


def downgrade():
    raise RuntimeError("Legacy values may contain user data; restore a verified backup instead")
