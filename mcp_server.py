#!/usr/bin/env python3
"""Zero-dependency stdio MCP Server for Agent Long Memory.

Works out-of-the-box with Claude Code, Codex, Cursor, Windsurf, Gemini CLI,
Antigravity, and any MCP-compatible client using Python 3.10+ standard library.
"""
import argparse
import io
import json
import os
import sys
from contextlib import redirect_stdout
from typing import Any, Dict, List

from long_memory.core import archive_memory, remember, search_rows
from long_memory.db import ALLOWED_CLASSIFICATIONS, get_conn, set_db_path

SERVER_INFO = {"name": "agent-long-memory", "version": "0.2.0"}
PROTOCOL_VERSION = "2024-11-05"

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "memory_search",
        "description": "Search active long-term memories using FTS5 trigram and multi-keyword matching.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search keywords (space-separated supported)."},
                "category": {"type": "string", "enum": list(ALLOWED_CLASSIFICATIONS)},
                "source": {"type": "string", "description": "Filter by agent source (e.g. codex, claude, antigravity)."},
                "subject": {"type": "string", "description": "Filter by subject (e.g. self, network, system)."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 8},
                "include_archived": {"type": "boolean", "default": False},
            },
            "required": ["query"],
        },
    },
    {
        "name": "memory_remember",
        "description": "Store a durable, non-secret memory entry (auto-redacts API keys, tokens, and passwords).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "category": {"type": "string", "enum": list(ALLOWED_CLASSIFICATIONS), "default": "knowledge"},
                "topic": {"type": "string", "description": "Concise topic title."},
                "content": {"type": "string", "description": "Detailed factual content, root cause, or rule."},
                "tags": {"type": "string", "default": "", "description": "Comma-separated tags."},
                "importance": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                "source": {"type": "string", "default": "agent"},
                "subject": {"type": "string", "default": "self"},
            },
            "required": ["topic", "content"],
        },
    },
    {
        "name": "memory_stats",
        "description": "Return active/archived counts and breakdowns by classification, subject, and tier.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "memory_recent",
        "description": "List the most recently updated active memories.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                "category": {"type": "string", "enum": list(ALLOWED_CLASSIFICATIONS)},
                "source": {"type": "string"},
            },
        },
    },
    {
        "name": "memory_archive",
        "description": "Sync-safe soft archive a memory by ID (sets archived=1 without hard deletion).",
        "inputSchema": {
            "type": "object",
            "properties": {"memory_id": {"type": "integer", "minimum": 1}},
            "required": ["memory_id"],
        },
    },
]


def _row_to_dict(row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "classification": row["classification"],
        "topic": row["topic"],
        "content": row["content"],
        "tags": row["tags"] or "",
        "importance": row["importance"],
        "source": row["source"],
        "subject": row["subject"] or "self",
        "tier": row["tier"] or "warm",
        "archived": bool(row["archived"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _call_tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    if name == "memory_search":
        rows = search_rows(
            query=args["query"],
            category=args.get("category"),
            source=args.get("source"),
            subject=args.get("subject"),
            limit=int(args.get("limit", 8)),
            include_archived=bool(args.get("include_archived", False)),
        )
        payload = [_row_to_dict(r) | {"score": s} for r, s in rows]
        return {"ok": True, "count": len(payload), "results": payload}

    if name == "memory_remember":
        buf = io.StringIO()
        with redirect_stdout(buf):
            ok = remember(
                category=args.get("category", "knowledge"),
                topic=args["topic"],
                content=args["content"],
                tags=args.get("tags", ""),
                importance=int(args.get("importance", 3)),
                source=args.get("source") or os.environ.get("AGENT_SOURCE", "agent"),
                subject=args.get("subject", "self"),
            )
        return {"ok": bool(ok), "message": buf.getvalue().strip()}

    if name == "memory_stats":
        conn = get_conn()
        try:
            active = conn.execute("SELECT COUNT(*) FROM memories WHERE archived IS NULL OR archived = 0").fetchone()[0]
            archived = conn.execute("SELECT COUNT(*) FROM memories WHERE archived = 1").fetchone()[0]
            by_cls = {r[0]: r[1] for r in conn.execute("SELECT classification, COUNT(*) FROM memories WHERE archived IS NULL OR archived = 0 GROUP BY classification ORDER BY COUNT(*) DESC")}
            by_tier = {r[0] or "null": r[1] for r in conn.execute("SELECT tier, COUNT(*) FROM memories WHERE archived IS NULL OR archived = 0 GROUP BY tier ORDER BY COUNT(*) DESC")}
            by_subj = {r[0] or "self": r[1] for r in conn.execute("SELECT subject, COUNT(*) FROM memories WHERE archived IS NULL OR archived = 0 GROUP BY subject ORDER BY COUNT(*) DESC")}
            return {
                "active": active,
                "archived": archived,
                "total": active + archived,
                "by_classification": by_cls,
                "by_tier": by_tier,
                "by_subject": by_subj,
            }
        finally:
            conn.close()

    if name == "memory_recent":
        conn = get_conn()
        try:
            sql = "SELECT * FROM memories WHERE (archived IS NULL OR archived = 0)"
            params: List[Any] = []
            if args.get("category"):
                sql += " AND classification = ?"
                params.append(args["category"])
            if args.get("source"):
                sql += " AND source = ?"
                params.append(args["source"])
            sql += " ORDER BY datetime(COALESCE(updated_at, created_at)) DESC, id DESC LIMIT ?"
            params.append(int(args.get("limit", 10)))
            rows = [_row_to_dict(r) for r in conn.execute(sql, params).fetchall()]
            return {"count": len(rows), "results": rows}
        finally:
            conn.close()

    if name == "memory_archive":
        buf = io.StringIO()
        with redirect_stdout(buf):
            ok = archive_memory(int(args["memory_id"]))
        return {"ok": ok, "message": buf.getvalue().strip()}

    raise ValueError(f"Unknown tool: {name}")


def _handle_request(msg: Dict[str, Any]) -> Dict[str, Any] | None:
    req_id = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}

    if method == "notifications/initialized":
        return None
    if req_id is None:
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments") or {}
        try:
            res = _call_tool(tool_name, tool_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                },
            }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio():
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue
        resp = _handle_request(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def main():
    parser = argparse.ArgumentParser(description="Agent Long Memory MCP Server (stdio)")
    parser.add_argument("--db", help="Path to SQLite memory database (overrides AGENT_MEMORY_DB)")
    args = parser.parse_args()
    if args.db:
        set_db_path(args.db)
    serve_stdio()


if __name__ == "__main__":
    main()
