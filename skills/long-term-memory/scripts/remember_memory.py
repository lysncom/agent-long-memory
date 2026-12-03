#!/usr/bin/env python3
"""Write one durable, non-secret memory entry to the local SQLite database."""
import argparse
import datetime as dt
import hashlib
import os
import sqlite3
from pathlib import Path

DEFAULT_DB = Path(os.environ.get("AGENT_MEMORY_DB", Path.home() / ".agent-memory" / "long_memory.db")).expanduser()
CLASSES = ("user", "project", "health", "knowledge", "decision", "rule", "preference", "workflow", "error", "config")


def main():
    p = argparse.ArgumentParser(description="Store a durable entry into long-term memory")
    p.add_argument("topic")
    p.add_argument("content")
    p.add_argument("--classification", choices=CLASSES, default="knowledge")
    p.add_argument("--subject", default="self")
    p.add_argument("--source", default=os.environ.get("AGENT_SOURCE", "agent"))
    p.add_argument("--tags", default="")
    p.add_argument("--importance", type=int, choices=range(1, 6), default=3)
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    a = p.parse_args()

    if not a.db.is_file():
        raise SystemExit(f"Memory database not found: {a.db} (run: python -m long_memory init)")

    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    digest = hashlib.sha256((a.topic + "\n" + a.content).encode("utf-8")).hexdigest()
    conn = sqlite3.connect(a.db)
    row = conn.execute("SELECT id FROM memories WHERE content_hash = ?", (digest,)).fetchone()
    if row:
        conn.execute(
            "UPDATE memories SET content=?, tags=?, importance=?, updated_at=?, tier='hot', archived=0 WHERE id=?",
            (a.content, a.tags, a.importance, now, row[0]),
        )
        memory_id = row[0]
    else:
        cur = conn.execute(
            """INSERT INTO memories
               (classification, topic, content, tags, importance, source, created_at, updated_at, subject, tier, confidence, content_hash)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'hot', 1.0, ?)""",
            (a.classification, a.topic, a.content, a.tags, a.importance, a.source, now, now, a.subject, digest),
        )
        memory_id = cur.lastrowid
    try:
        conn.execute("INSERT INTO memories_fts(memories_fts) VALUES('rebuild')")
    except sqlite3.OperationalError:
        pass
    conn.commit()
    conn.close()
    print(memory_id)


if __name__ == "__main__":
    main()
