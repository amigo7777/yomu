"""Validate/import a small native dictionary JSON snapshot without touching legacy data."""
import argparse
import json
from pathlib import Path

from app.db import SessionLocal, engine
from app.migrate import require_schema_head
from app.kb.lexicon_import import SnapshotInput, insert_snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--validate-only", action="store_true", help="Validate input without database writes")
    args = parser.parse_args()
    snapshot = SnapshotInput.model_validate_json(args.path.read_bytes())
    if args.validate_only:
        print(json.dumps({"valid": True, "dataset": snapshot.dataset.key,
                          "version": snapshot.dataset.version, "lexemes": len(snapshot.entries)}, ensure_ascii=False))
        return
    require_schema_head(engine)
    with SessionLocal.begin() as db:
        result = insert_snapshot(db, snapshot)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
