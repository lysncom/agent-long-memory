# Multi-Node Conservative SQLite Sync

Synchronize `long_memory.db` across multiple machines (e.g., Desktop, NAS, VPS/Server, Docker containers) without data loss or ID collisions.

## Design Guarantees

- **Per-node ID preservation**: Each node keeps its own auto-increment IDs; links and scenario items are mapped by `(content_hash, topic, content)` identity during merge.
- **No accidental deletion**: Missing rows on one node never delete rows on another; soft-archiving (`archived = 1`) with newer `updated_at` propagates cleanly.
- **Last-Write-Wins (LWW) versioning**: Compares `(time_rank(updated_at or created_at), archived, digest(body))`.
- **Orphan & integrity guards**: Validates FTS5 integrity (`integrity-check`), `PRAGMA quick_check`, and unchanged orphan counts inside a single `BEGIN IMMEDIATE` transaction.
- **Zero content logging**: Snapshots and merge summaries never log private memory text.

## Configuration

Copy `nodes.example.json` to `nodes.json` (git-ignored) and map each node to its local SQLite path:

```json
{
  "desktop": "/path/to/desktop/long_memory.db",
  "nas": "/path/to/nas/long_memory.db"
}
```

## Example Usage (Snapshot + Merge)

```bash
# Export snapshot from node A
echo '{"op":"snapshot","backup":"sync-20260101"}' | python sync/memory_sync_agent.py --node desktop --db ~/.agent-memory/long_memory.db > snap_a.json

# Or call via restricted SSH forced-command on remote node, then merge locally using memory_sync_core.merge_snapshot()
```

For periodic sync, trigger your coordinator every 1–5 minutes via `systemd` timer, `cron`, or Windows Task Scheduler.
