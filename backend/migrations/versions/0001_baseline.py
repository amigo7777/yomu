"""Adopt the pre-Alembic Yomu schema or create it on an empty database.

Frozen schema from PR 52; never import live ORM definitions here.
"""
from alembic import op
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None

BASELINE = sa.MetaData()

sa.Table(
    'dict_entries', BASELINE,
    sa.Column('id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('lang', sa.String(length=8), nullable=False),
    sa.Column('headword', sa.String(length=200), nullable=False),
    sa.Column('reading', sa.String(length=200), nullable=True),
    sa.Column('glosses', postgresql.JSONB(), nullable=False),
    sa.Column('level', sa.String(length=16), nullable=True),
    sa.Index('ix_dict_lang_headword', 'lang', 'headword', unique=False),
)

sa.Table(
    'dictionary_datasets', BASELINE,
    sa.Column('id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('key', sa.String(length=80), nullable=False),
    sa.Column('version', sa.String(length=80), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('source_url', sa.Text(), nullable=True),
    sa.Column('license_name', sa.String(length=200), nullable=False),
    sa.Column('license_url', sa.Text(), nullable=True),
    sa.Column('attribution', sa.Text(), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False, server_default=sa.text('true')),
    sa.UniqueConstraint('key', 'version', name='uq_dictionary_dataset_version'),
)

sa.Table(
    'enrichments', BASELINE,
    sa.Column('id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('kind', sa.String(length=8), nullable=False),
    sa.Column('lang', sa.String(length=8), nullable=False),
    sa.Column('key', sa.String(length=100), nullable=False),
    sa.Column('reading', sa.String(length=100), nullable=True),
    sa.Column('ru', postgresql.JSONB(), nullable=False),
    sa.Column('confidence', sa.String(length=8), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('model', sa.String(length=80), nullable=True),
    sa.Column('prompt_version', sa.String(length=16), nullable=True),
    sa.Column('note', sa.String(length=200), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
    sa.UniqueConstraint('kind', 'lang', 'key', name='uq_enrich_kind_lang_key'),
)

sa.Table(
    'grammar_items', BASELINE,
    sa.Column('id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('lang', sa.String(length=8), nullable=False),
    sa.Column('key', sa.String(length=100), nullable=False),
    sa.Column('aliases', postgresql.JSONB(), nullable=False),
    sa.Column('kind', sa.String(length=24), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('explanation', sa.Text(), nullable=False),
    sa.Column('examples', postgresql.JSONB(), nullable=False),
    sa.Column('level', sa.String(length=16), nullable=True),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.UniqueConstraint('lang', 'key', name='uq_grammar_lang_key'),
)

sa.Table(
    'kanji_entries', BASELINE,
    sa.Column('literal', sa.String(length=4), nullable=False, primary_key=True),
    sa.Column('meanings_en', postgresql.JSONB(), nullable=False),
    sa.Column('meanings_ru', postgresql.JSONB(), nullable=False),
    sa.Column('on_readings', postgresql.JSONB(), nullable=False),
    sa.Column('kun_readings', postgresql.JSONB(), nullable=False),
    sa.Column('strokes', sa.Integer(), nullable=True),
    sa.Column('grade', sa.Integer(), nullable=True),
)

sa.Table(
    'name_entries', BASELINE,
    sa.Column('id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('headword', sa.String(length=100), nullable=False),
    sa.Column('reading', sa.String(length=100), nullable=False),
    sa.Column('types', postgresql.JSONB(), nullable=False),
    sa.Column('gloss', sa.String(length=200), nullable=True),
    sa.Index('ix_name_entries_headword', 'headword', unique=False),
)

sa.Table(
    'translation_cache', BASELINE,
    sa.Column('key', sa.String(length=64), nullable=False, primary_key=True),
    sa.Column('value', postgresql.JSONB(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
)

sa.Table(
    'users', BASELINE,
    sa.Column('id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('email', sa.String(length=255), nullable=False),
    sa.Column('password_hash', sa.String(length=255), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Index('ix_users_email', 'email', unique=True),
)

sa.Table(
    'books', BASELINE,
    sa.Column('id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('owner_id', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('lang', sa.String(length=8), nullable=False),
    sa.Column('visibility', sa.String(length=16), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('file_key', sa.String(length=500), nullable=False),
    sa.Column('paragraphs_count', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['owner_id'], ['users.id']),
    sa.Index('ix_books_owner_id', 'owner_id', unique=False),
)

sa.Table(
    'dictionary_lexemes', BASELINE,
    sa.Column('id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('dataset_id', sa.Integer(), nullable=False),
    sa.Column('external_id', sa.String(length=200), nullable=False),
    sa.Column('lang', sa.String(length=8), nullable=False),
    sa.Column('headword', sa.String(length=200), nullable=False),
    sa.Column('reading', sa.String(length=200), nullable=True),
    sa.Column('level', sa.String(length=16), nullable=True),
    sa.ForeignKeyConstraint(['dataset_id'], ['dictionary_datasets.id'], ondelete='CASCADE'),
    sa.UniqueConstraint('dataset_id', 'external_id', name='uq_dictionary_lexeme_external'),
    sa.Index('ix_dictionary_lexeme_language_headword', 'lang', 'headword', unique=False),
)

sa.Table(
    'dictionary_senses', BASELINE,
    sa.Column('id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('lexeme_id', sa.Integer(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('pos', sa.String(length=100), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.CheckConstraint('position >= 0', name='ck_dictionary_sense_position'),
    sa.ForeignKeyConstraint(['lexeme_id'], ['dictionary_lexemes.id'], ondelete='CASCADE'),
    sa.UniqueConstraint('lexeme_id', 'position', name='uq_dictionary_sense_position'),
)

sa.Table(
    'paragraphs', BASELINE,
    sa.Column('id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('book_id', sa.Integer(), nullable=False),
    sa.Column('idx', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('tokens', postgresql.JSONB(), nullable=False),
    sa.ForeignKeyConstraint(['book_id'], ['books.id'], ondelete='CASCADE'),
    sa.Index('ix_paragraph_book_idx', 'book_id', 'idx', unique=False),
)

sa.Table(
    'reading_positions', BASELINE,
    sa.Column('user_id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('book_id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('paragraph', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['book_id'], ['books.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
)

sa.Table(
    'vocab_items', BASELINE,
    sa.Column('id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('lang', sa.String(length=8), nullable=False),
    sa.Column('word', sa.String(length=200), nullable=False),
    sa.Column('surface', sa.String(length=200), nullable=False),
    sa.Column('reading', sa.String(length=200), nullable=True),
    sa.Column('translation', sa.Text(), nullable=True),
    sa.Column('context', sa.Text(), nullable=True),
    sa.Column('book_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['book_id'], ['books.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id']),
    sa.UniqueConstraint('user_id', 'lang', 'word', name='uq_vocab_user_lang_word'),
    sa.Index('ix_vocab_items_user_id', 'user_id', unique=False),
)

sa.Table(
    'dictionary_glosses', BASELINE,
    sa.Column('id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('sense_id', sa.Integer(), nullable=False),
    sa.Column('lang', sa.String(length=8), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.CheckConstraint('length(trim(text)) > 0', name='ck_dictionary_gloss_nonblank'),
    sa.CheckConstraint('position >= 0', name='ck_dictionary_gloss_position'),
    sa.ForeignKeyConstraint(['sense_id'], ['dictionary_senses.id'], ondelete='CASCADE'),
    sa.UniqueConstraint('sense_id', 'lang', 'position', name='uq_dictionary_gloss_position'),
)

sa.Table(
    'vocab_translations', BASELINE,
    sa.Column('item_id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('target_lang', sa.String(length=8), nullable=False, primary_key=True),
    sa.Column('translation_lang', sa.String(length=8), nullable=True),
    sa.Column('kind', sa.String(length=8), nullable=False),
    sa.Column('translation', sa.Text(), nullable=True),
    sa.Column('source', sa.String(length=100), nullable=True),
    sa.Column('trust', sa.String(length=16), nullable=True),
    sa.Column('surface', sa.String(length=200), nullable=False),
    sa.Column('reading', sa.String(length=200), nullable=True),
    sa.Column('context', sa.Text(), nullable=True),
    sa.Column('book_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint("target_lang IN ('ru','en','ja','ko')", name='ck_vocab_target_lang'),
    sa.CheckConstraint("translation_lang IS NULL OR translation_lang IN ('ru','en','ja','ko')", name='ck_vocab_translation_lang'),
    sa.CheckConstraint("kind IN ('word','name','legacy')", name='ck_vocab_value_kind'),
    sa.CheckConstraint("(kind = 'legacy' AND translation_lang IS NULL) OR (kind != 'legacy' AND ((translation IS NULL AND translation_lang IS NULL) OR (translation IS NOT NULL AND translation_lang IS NOT NULL AND ((kind = 'word' AND translation_lang = target_lang) OR (kind = 'name' AND translation_lang = 'ru')))))", name='ck_vocab_value_language'),
    sa.ForeignKeyConstraint(['book_id'], ['books.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['item_id'], ['vocab_items.id'], ondelete='CASCADE'),
)

sa.Table(
    'study_schedules', BASELINE,
    sa.Column('item_id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('target_lang', sa.String(length=8), nullable=False, primary_key=True),
    sa.Column('due_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('card_data', sa.Text(), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.CheckConstraint('revision > 0', name='ck_study_schedule_revision'),
    sa.ForeignKeyConstraint(['item_id', 'target_lang'], ['vocab_translations.item_id', 'vocab_translations.target_lang'], ondelete='CASCADE'),
    sa.Index('ix_study_schedules_due_at', 'due_at', unique=False),
)

sa.Table(
    'study_reviews', BASELINE,
    sa.Column('item_id', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('target_lang', sa.String(length=8), nullable=False, primary_key=True),
    sa.Column('revision', sa.Integer(), nullable=False, primary_key=True),
    sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('rating', sa.Integer(), nullable=False),
    sa.Column('due_at', sa.DateTime(timezone=True), nullable=False),
    sa.CheckConstraint('rating BETWEEN 1 AND 4', name='ck_study_review_rating'),
    sa.ForeignKeyConstraint(['item_id', 'target_lang'], ['study_schedules.item_id', 'study_schedules.target_lang'], ondelete='CASCADE'),
)


def _check_definitions(connection, table_name):
    return dict(connection.execute(sa.text("""
        SELECT conname, pg_get_constraintdef(oid)
        FROM pg_constraint
        WHERE conrelid = to_regclass(:table_name) AND contype = 'c'
    """), {"table_name": table_name}).all())


def _expected_check_definitions(connection, table):
    # PostgreSQL itself normalizes casts, parentheses and IN expressions.
    # An empty temporary table provides the canonical form without touching
    # any user rows or attempting to replace existing constraints.
    reference = sa.Table(
        "yomu_baseline_check_" + table.name, sa.MetaData(),
        *(sa.Column(c.name, c.type) for c in table.columns),
        *(sa.CheckConstraint(str(c.sqltext), name=c.name)
          for c in table.constraints if isinstance(c, sa.CheckConstraint)),
        prefixes=["TEMPORARY"], postgresql_on_commit="DROP",
    )
    reference.create(connection)
    try:
        return _check_definitions(connection, "pg_temp." + reference.name)
    finally:
        reference.drop(connection)



def upgrade():
    connection = op.get_bind()
    existing = set(sa.inspect(connection).get_table_names())
    # Existing tables are never dropped, rewritten or silently stamped.
    for table in BASELINE.sorted_tables:
        if table.name not in existing:
            table.create(connection)

    inspector = sa.inspect(connection)
    problems = []
    for table in BASELINE.sorted_tables:
        primary_key = inspector.get_pk_constraint(table.name)["constrained_columns"]
        if primary_key != list(table.primary_key.columns.keys()):
            problems.append(f"{table.name}: primary key differs")
        expected_checks = {
            c.name for c in table.constraints if isinstance(c, sa.CheckConstraint)
        }
        actual_checks = {c["name"] for c in inspector.get_check_constraints(table.name)}
        if expected_checks != actual_checks:
            problems.append(f"{table.name}: CHECK constraint names differ")
        elif expected_checks and table.name in existing:
            if _check_definitions(connection, table.name) != _expected_check_definitions(connection, table):
                problems.append(f"{table.name}: CHECK constraint definitions differ")

    # Compare column types/defaults/nullability, foreign keys, indexes and
    # unique constraints. PRIMARY KEY and CHECK are verified separately above.
    migration = MigrationContext.configure(connection, opts={
        "compare_type": True,
        "compare_server_default": True,
    })
    differences = compare_metadata(migration, BASELINE)
    if problems or differences:
        raise RuntimeError(
            "Existing database differs from the frozen Yomu baseline; "
            "migration aborted. Do not stamp head or delete volumes. "
            f"Constraint problems: {problems!r}; schema differences: {differences!r}"
        )


def downgrade():
    # A baseline can adopt tables containing pre-existing user data.
    raise RuntimeError("Downgrading the adopted baseline is unsafe; restore a verified backup instead")
