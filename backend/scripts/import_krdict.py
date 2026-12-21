"""Validate/import the official Korean Basic Dictionary LMF XML ZIP."""
import argparse
import json
from pathlib import Path

from app.kb.krdict import import_krdict


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--replace-active", action="store_true",
                        help="Disable previous revisions only after a successful import")
    args = parser.parse_args()
    if args.validate_only:
        result = import_krdict(args.path)
        result["valid"] = True
    else:
        from app.db import SessionLocal
        with SessionLocal.begin() as db:
            result = import_krdict(args.path, db, replace_active=args.replace_active)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
