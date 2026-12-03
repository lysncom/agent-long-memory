#!/usr/bin/env python3
"""Read-only search of the agent long-term memory SQLite database."""
import argparse
import json
import os
import sqlite3
from pathlib import Path

DEFAULT_DB = Path(os.environ.get("AGENT_MEMORY_DB", Path.home() / ".agent-memory" / "long_memory.db")).expanduser()


def main():
    p = argparse.ArgumentParser(description="Query agent long-term memory")
    p.add_argument("keywords", help="Space-separated search keywords")
    p.add_argument("-n", "--limit", type=int, default=8)
    p.add_argument("--classification")
    p.add_argument("--subject")
    p.add_argument("--source")
    p.add_argument("--include-archived", action="store_true")
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    a = p.parse_args()

    if not a.db.is_file():
        raise SystemExit(f"Memory database not found: {a.db}")

    conn = sqlite3.connect(a.db)
    conn.row_factory = sqlite3.Row
    where, values = [], []
    if not a.include_archived:
        where.append("(archived IS NULL OR archived = 0)")
    for term in [x for x in a.keywords.split() if x]:
        where.append("(topic LIKE ? OR content LIKE ? OR tags LIKE ?)")
        values.extend([f"%{term}%"] * 3)
    if a.classification:
        where.append("classification = ?")
        values.append(a.classification)
    if a.subject:
        where.append("subject = ?")
        values.append(a.subject)
    if a.source:
        where.append("source = ?")
        values.append(a.source)

    sql = "SELECT id, classification, topic, content, tags, importance, source, subject, updated_at FROM memories"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY importance DESC, datetime(updated_at) DESC LIMIT ?"

    rows = [dict(r) for r in conn.execute(sql, [*values, a.limit])]
    conn.close()
    print(json.dumps(rows, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
