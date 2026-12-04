"""One-time cleanup of uppercase athlete surnames, preserving all stored IDs.

Preview: uv run python normalize_athlete_surnames.py --db /path/to/tippspiel.db
Apply:   uv run python normalize_athlete_surnames.py --db /path/to/tippspiel.db --execute

The preview opens the database read-only. Execution updates only Athletes.last_name
in one transaction. Repeating execution is safe; no application startup, network
access, seed-file changes, or schema migration is involved.
"""

import argparse
from pathlib import Path
import sqlite3

from src.athlete_names import normalize_surname


def normalize_database(db_path: Path, execute: bool = False) -> list[dict]:
    """Preview or apply surname changes in an existing database without replacing IDs."""
    mode = "rw" if execute else "ro"
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode={mode}", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            if execute:
                conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute("SELECT id, first_name, last_name FROM Athletes ORDER BY id").fetchall()
            changes = []
            for row in rows:
                surname = normalize_surname(row["last_name"])
                if surname != row["last_name"]:
                    changes.append({
                        "id": row["id"], "first_name": row["first_name"],
                        "old_last_name": row["last_name"], "new_last_name": surname,
                    })
            if execute:
                conn.executemany(
                    "UPDATE Athletes SET last_name = ? WHERE id = ?",
                    [(change["new_last_name"], change["id"]) for change in changes],
                )
        return changes
    finally:
        conn.close()


def main(argv=None):
    """Print the cleanup preview and apply it only when --execute is supplied."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", required=True, type=Path, help="Path to the existing SQLite database.")
    parser.add_argument("--execute", action="store_true", help="Apply changes; otherwise only preview them.")
    args = parser.parse_args(argv)
    try:
        changes = normalize_database(args.db, execute=args.execute)
    except (sqlite3.Error, OSError) as exc:
        parser.exit(1, f"Surname cleanup failed: {exc}\n")
    for change in changes:
        print(f"{change['id']}: {change['first_name']} {change['old_last_name']} -> {change['new_last_name']}")
    if args.execute:
        print(f"Updated {len(changes)} surnames. All athlete IDs and references were preserved.")
    else:
        print(f"Dry run: {len(changes)} surnames would change. Run with --execute to apply.")


if __name__ == "__main__":
    main()
