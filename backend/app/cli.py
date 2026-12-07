"""Command-line interface for database seeding and CSV imports."""

import argparse
import json
from pathlib import Path
import sys

from app.core.config import resolve_repo_data_dir
from app.db.session import SessionLocal
from app.services.importer import ImportValidationError, import_directory
from app.services.seed import seed_demo_users


def _cmd_seed_demo_users() -> int:
    with SessionLocal() as db:
        created = seed_demo_users(db)
    print(json.dumps({"users_created": created}))
    return 0


def _cmd_import_dir(raw_path: str | None, *, with_demo_users: bool = False) -> int:
    target = Path(raw_path) if raw_path else resolve_repo_data_dir()
    with SessionLocal() as db:
        try:
            batch = import_directory(db, target, source="cli")
        except ImportValidationError as exc:
            print(f"Import failed: {exc}", file=sys.stderr)
            return 1
        print(
            json.dumps(
                {
                    "batch_id": batch.id,
                    "files_processed": batch.files_processed,
                    "summary": batch.summary,
                    "issue_count": len(batch.issues),
                },
                indent=2,
            )
        )
        # Demo accounts have published passwords, so a routine import never creates
        # them. Only the sample-data quickstart asks for them, after a clean import.
        if with_demo_users:
            seed_demo_users(db)
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(description="ERISA Claims CRM CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser(
        "seed-demo-users",
        aliases=["seed-users"],
        help="Create the demo analyst/admin accounts if missing (idempotent)",
    )

    imp = sub.add_parser("import-dir", help="Import CSVs from a directory")
    imp.add_argument("path", nargs="?", default=None, help="Directory containing CSV files")
    imp.add_argument(
        "--with-demo-users",
        action="store_true",
        help="Also create the demo accounts (sample data only; their passwords are public)",
    )

    args = parser.parse_args(argv)
    if args.command in ("seed-demo-users", "seed-users"):
        return _cmd_seed_demo_users()
    if args.command == "import-dir":
        return _cmd_import_dir(args.path, with_demo_users=args.with_demo_users)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
