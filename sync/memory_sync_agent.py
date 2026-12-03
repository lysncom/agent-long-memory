"""Generic JSON-over-stdin/stdout endpoint for multi-node SQLite memory sync.

Configure nodes via --db <path> or --config <nodes.json> --node <name>
(or AGENT_MEMORY_SYNC_CONFIG env var).
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from memory_sync_core import TZ, connect, export_snapshot, merge_snapshot

LIMIT = 48 * 1024 * 1024


def load_node_dbs(config_path):
    cfg = Path(config_path).expanduser()
    if not cfg.is_file():
        raise FileNotFoundError(f"Node config not found: {cfg}")
    data = json.loads(cfg.read_text(encoding="utf-8"))
    return {name: Path(path).expanduser() for name, path in data.items()}


def backup_path(tag, backup_dir=None):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", tag):
        raise ValueError("Invalid backup label")
    parent = Path(backup_dir) if backup_dir else (Path(__file__).resolve().parent / "backups")
    parent.mkdir(mode=0o700, exist_ok=True)
    return parent / ("before-" + tag + ".db")


def add_record(db, topic, content, archived, source="sync-probe"):
    content_hash = hashlib.sha256((topic + "\n" + content).encode("utf-8")).hexdigest()
    now = dt.datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")
    with closing(connect(db)) as c, c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            "SELECT id FROM memories WHERE content_hash=? AND topic=? AND content=?",
            (content_hash, topic, content),
        ).fetchone()
        if row:
            return {"id": row[0], "content_hash": content_hash}
        cur = c.execute(
            "INSERT INTO memories (classification,topic,content,tags,importance,source,created_at,updated_at,archived,subject,tier,confidence,content_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "config",
                topic,
                content,
                "memory-sync",
                5 if not archived else 1,
                source,
                now,
                now,
                archived,
                "self",
                "hot",
                1.0,
                content_hash,
            ),
        )
        c.execute("INSERT INTO memories_fts(memories_fts) VALUES('rebuild')")
        return {"id": cur.lastrowid, "content_hash": content_hash}


def handle(node_name, db_path, request, backup_dir=None):
    db = Path(db_path).expanduser()
    if not db.is_file():
        raise FileNotFoundError(f"Configured database is missing: {db}")
    operation = request["op"]
    if operation == "snapshot":
        tag = request.get("backup")
        target = backup_path(tag, backup_dir) if tag else None
        if target and target.exists():
            snapshot = export_snapshot(db)
            snapshot["backup_path"] = str(target)
            return snapshot
        snapshot = export_snapshot(db, backup_path=target)
        if target:
            snapshot["backup_path"] = str(target)
        return snapshot
    if operation == "merge":
        return merge_snapshot(db, request["snapshot"], request["origin"])
    if operation == "preview":
        parent = Path(backup_dir) if backup_dir else (Path(__file__).resolve().parent / "backups")
        parent.mkdir(mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="preview-", dir=parent) as folder:
            preview = Path(folder) / "preview.db"
            shutil.copyfile(backup_path(request["backup"], backup_dir), preview)
            results = {origin: merge_snapshot(preview, snap, origin) for origin, snap in request["sources"].items()}
            return {"results": results, "summary": export_snapshot(preview)["summary"]}
    if operation == "verify":
        snap = export_snapshot(db)
        with closing(connect(db, readonly=True)) as c:
            probes = {
                h: bool(c.execute("SELECT 1 FROM memories WHERE content_hash=? AND archived=1", (h,)).fetchone())
                for h in request.get("probe_hashes", [])
            }
        return {"summary": snap["summary"], "probes": probes}
    if operation == "probe":
        tag = request["tag"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", tag):
            raise ValueError("Invalid verification label")
        return add_record(db, f"sync-probe {tag} {node_name}", f"Archived sync verification probe from {node_name}.", 1)
    raise ValueError("Unsupported endpoint operation")


def main():
    parser = argparse.ArgumentParser(description="Multi-node SQLite memory sync endpoint")
    parser.add_argument("--node", required=True, help="Logical node name (e.g. desktop, nas, server)")
    parser.add_argument("--db", help="Direct path to SQLite database (overrides --config)")
    parser.add_argument(
        "--config",
        default=os.environ.get("AGENT_MEMORY_SYNC_CONFIG", ""),
        help="Path to nodes.json mapping node names to database paths",
    )
    parser.add_argument("--backup-dir", default=None, help="Directory for pre-sync backups")
    args = parser.parse_args()

    os.umask(0o077)
    try:
        if args.db:
            db_path = Path(args.db)
        elif args.config:
            dbs = load_node_dbs(args.config)
            if args.node not in dbs:
                raise KeyError(f"Node '{args.node}' not found in {args.config}")
            db_path = dbs[args.node]
        else:
            db_path = Path(os.environ.get("AGENT_MEMORY_DB", Path.home() / ".agent-memory" / "long_memory.db"))

        raw = sys.stdin.buffer.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError("Request exceeds size limit")
        result = {"ok": True, "result": handle(args.node, db_path, json.loads(raw.decode("utf-8")), args.backup_dir)}
    except Exception as error:
        result = {"ok": False, "error": type(error).__name__, "detail": str(error)[:320]}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
