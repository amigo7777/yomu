"""Validate or import a local bilingual WikDict TEI snapshot."""
import argparse
import json
from pathlib import Path

from app.kb.wikdict import PAIRS, import_wikdict


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--pair", required=True, choices=PAIRS)
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--replace-active", action="store_true",
                        help="Disable previous revisions of this pair only after successful import")
    args = parser.parse_args()
    if args.validate_only:
        result = import_wikdict(args.path, args.pair)
        result["valid"] = True
    else:
        from app.db import SessionLocal
        with SessionLocal.begin() as db:
            result = import_wikdict(args.path, args.pair, db, replace_active=args.replace_active)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
