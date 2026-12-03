"""Conservative SQLite memory replication. No record contents are logged.

Each node retains its IDs and historical duplicate rows. Missing rows never
mean deletion. Graph references are mapped by memory/scenario identity.
"""
import base64
import datetime as dt
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

TABLES = ('memories', 'scenarios', 'memory_links', 'scenario_items')
TZ = dt.timezone(dt.timedelta(hours=int(os.environ.get('MEMORY_SYNC_TZ_OFFSET', '0'))))


def encode(value):
    if isinstance(value, bytes):
        return {'__sqlite_blob_b64__': base64.b64encode(value).decode('ascii')}
    if isinstance(value, dict):
        return {k: encode(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode(v) for v in value]
    return value


def decode(value):
    if isinstance(value, dict):
        if set(value) == {'__sqlite_blob_b64__'}:
            return base64.b64decode(value['__sqlite_blob_b64__'], validate=True)
        return {k: decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [decode(v) for v in value]
    return value


def canonical(value):
    return json.dumps(encode(value), ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def digest(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def memory_identity(row):
    topic, content = row.get('topic') or '', row.get('content') or ''
    stored = row.get('content_hash') or hashlib.sha256((topic+'\n'+content).encode('utf-8')).hexdigest()
    return (stored, topic, content)


def scenario_identity(row):
    return (row.get('name') or '', row.get('description') or '', row.get('keywords') or '')


def time_rank(value):
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=TZ)
        parsed = parsed.astimezone(dt.timezone.utc)
        return (parsed.toordinal()*86400 + parsed.hour*3600 + parsed.minute*60 + parsed.second, parsed.microsecond)
    except (ValueError, TypeError, OverflowError):
        return (0, 0)


def version(row):
    body = {k: v for k, v in row.items() if k != 'id'}
    return (time_rank(row.get('updated_at') or row.get('created_at')), int(bool(row.get('archived'))), digest(body))


def connect(path, readonly=False):
    if readonly:
        c = sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True, timeout=30)
    else:
        c = sqlite3.connect(str(path), timeout=30)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA busy_timeout=30000')
    return c


def app_tables(c):
    names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    unknown = {
        n for n in names
        if not n.startswith(('sqlite_', 'memories_fts', '_memory_sync_', 'conversations'))
    } - set(TABLES)
    if unknown:
        raise RuntimeError('Unrecognized application tables: '+','.join(sorted(unknown)))
    missing = set(TABLES)-names
    if missing:
        raise RuntimeError('Missing application tables: '+','.join(sorted(missing)))


def read_rows(c, table):
    if table not in TABLES:
        raise ValueError('Invalid table')
    return [dict(r) for r in c.execute('SELECT * FROM '+table+' ORDER BY id')]


def orphan_counts(c):
    return {
        'links_source': c.execute('SELECT count(*) FROM memory_links l LEFT JOIN memories m ON m.id=l.source_id WHERE m.id IS NULL').fetchone()[0],
        'links_target': c.execute('SELECT count(*) FROM memory_links l LEFT JOIN memories m ON m.id=l.target_id WHERE m.id IS NULL').fetchone()[0],
        'items_memory': c.execute('SELECT count(*) FROM scenario_items s LEFT JOIN memories m ON m.id=s.memory_id WHERE m.id IS NULL').fetchone()[0],
        'items_scenario': c.execute('SELECT count(*) FROM scenario_items s LEFT JOIN scenarios c ON c.id=s.scenario_id WHERE c.id IS NULL').fetchone()[0],
    }


def summary_rows(tables):
    best = {}
    for row in tables['memories']:
        ident = memory_identity(row)
        if ident not in best or version(row) > version(best[ident]):
            best[ident] = row
    identities = sorted(digest(k) for k in best)
    # ID and legacy related_to may be node-local; exclude them from the logical
    # row-state fingerprint. The raw related_to value itself is never rewritten.
    states = sorted(digest({k: v for k, v in r.items() if k not in ('id', 'related_to')}) for r in best.values())
    return {'counts': {k: len(v) for k, v in tables.items()}, 'unique_memories': len(best),
            'content_digest': digest(identities), 'memory_state_digest': digest(states)}


def export_snapshot(db_path, backup_path=None):
    src = connect(db_path, readonly=True)
    snap = sqlite3.connect(':memory:')
    snap.row_factory = sqlite3.Row
    try:
        src.backup(snap)
    finally:
        src.close()
    try:
        app_tables(snap)
        if snap.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise RuntimeError('Source database failed quick_check')
        if backup_path:
            target = Path(backup_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise FileExistsError('Refusing to replace a pre-sync backup')
            old_umask = os.umask(0o077)
            try:
                with closing(sqlite3.connect(str(target))) as dest:
                    snap.backup(dest)
            finally:
                os.umask(old_umask)
        tables = {t: read_rows(snap, t) for t in TABLES}
        schema = {t: [r[1] for r in snap.execute('PRAGMA table_info('+t+')')] for t in TABLES}
        return {'protocol': 1, 'schema': schema, 'tables': encode(tables),
                'summary': dict(summary_rows(tables), orphans=orphan_counts(snap))}
    finally:
        snap.close()


def insert(c, table, row, assigned_id=None):
    row = dict(row)
    if assigned_id is not None:
        row['id'] = assigned_id
    fields = [k for k in row if k != 'id' or assigned_id is not None]
    if table not in TABLES or any(not k.replace('_', '').isalnum() for k in fields):
        raise ValueError('Invalid table or column')
    sql = 'INSERT INTO '+table+' ('+','.join('"'+k+'"' for k in fields)+') VALUES ('+','.join('?' for _ in fields)+')'
    return c.execute(sql, [row[k] for k in fields]).lastrowid


def update(c, table, row_id, row):
    fields = [k for k in row if k != 'id']
    c.execute('UPDATE '+table+' SET '+','.join('"'+k+'"=?' for k in fields)+' WHERE id=?', [row[k] for k in fields]+[row_id])


def merge_snapshot(db_path, payload, origin):
    if payload.get('protocol') != 1 or not isinstance(origin, str) or len(origin) > 40:
        raise ValueError('Unsupported snapshot or origin')
    incoming = decode(payload['tables'])
    if set(incoming) != set(TABLES):
        raise ValueError('Incomplete application snapshot')
    c = connect(db_path)
    changes = {'added_memories': 0, 'updated_memories': 0, 'added_scenarios': 0,
               'updated_scenarios': 0, 'added_links': 0, 'updated_links': 0,
               'added_items': 0, 'updated_items': 0, 'quarantined_references': 0}
    try:
        app_tables(c)
        for t in TABLES:
            cols = {r[1] for r in c.execute('PRAGMA table_info('+t+')')}
            if cols != set(payload['schema'][t]):
                raise RuntimeError('Schema mismatch in '+t)
            if any(set(row) != cols for row in incoming[t]):
                raise ValueError('Invalid row shape in '+t)
        c.execute('PRAGMA foreign_keys=OFF')
        c.execute('BEGIN IMMEDIATE')
        before_orphans = orphan_counts(c)
        existing = {t: read_rows(c, t) for t in TABLES}
        # Never let an imported row accidentally fill an old dangling numeric
        # reference and thereby attach that relationship to unrelated content.
        memory_ids = [r['id'] for r in existing['memories']]
        memory_ids += [r[k] for r in existing['memory_links'] for k in ('source_id', 'target_id')]
        memory_ids += [r['memory_id'] for r in existing['scenario_items']]
        scenario_ids = [r['id'] for r in existing['scenarios']]
        scenario_ids += [r['scenario_id'] for r in existing['scenario_items']]
        sequences = dict(c.execute('SELECT name,seq FROM sqlite_sequence'))
        next_ids = {'memories': max(memory_ids+[sequences.get('memories', 0), 0])+1,
                    'scenarios': max(scenario_ids+[sequences.get('scenarios', 0), 0])+1}
        c.execute('CREATE TABLE IF NOT EXISTS _memory_sync_unresolved (fingerprint TEXT PRIMARY KEY, origin TEXT NOT NULL, table_name TEXT NOT NULL, original_id INTEGER, row_json TEXT NOT NULL, first_seen TEXT NOT NULL)')

        def quarantine(table, row):
            fingerprint = digest([origin, table, row])
            cur = c.execute('INSERT OR IGNORE INTO _memory_sync_unresolved VALUES (?,?,?,?,?,?)',
                            (fingerprint, origin, table, row.get('id'), canonical(row), dt.datetime.now(TZ).isoformat()))
            changes['quarantined_references'] += cur.rowcount

        def merge_entities(table, identity, added_key, updated_key):
            by_id = {r['id']: r for r in existing[table]}
            best = {}
            for row in existing[table]:
                key = identity(row)
                if key not in best or version(row) > version(best[key]):
                    best[key] = row
            mapping = {}
            for row in incoming[table]:
                key = identity(row)
                chosen = best.get(key)
                same_id = by_id.get(row['id'])
                if chosen is None:
                    target_id = insert(c, table, row, assigned_id=next_ids[table])
                    next_ids[table] += 1
                    chosen = dict(row, id=target_id)
                    best[key] = chosen
                    by_id[target_id] = chosen
                    changes[added_key] += 1
                else:
                    if version(row) > version(chosen):
                        update(c, table, chosen['id'], row)
                        chosen = dict(row, id=chosen['id'])
                        best[key] = chosen
                        by_id[chosen['id']] = chosen
                        changes[updated_key] += 1
                mapping[row['id']] = same_id['id'] if same_id and identity(same_id) == key else chosen['id']
            return mapping

        mem_map = merge_entities('memories', memory_identity, 'added_memories', 'updated_memories')
        scenario_map = merge_entities('scenarios', scenario_identity, 'added_scenarios', 'updated_scenarios')
        links = {(r['source_id'], r['target_id'], r['relation_type']): r for r in existing['memory_links']}
        for row in incoming['memory_links']:
            if row['source_id'] not in mem_map or row['target_id'] not in mem_map:
                quarantine('memory_links', row)
                continue
            mapped = dict(row, source_id=mem_map[row['source_id']], target_id=mem_map[row['target_id']])
            key = (mapped['source_id'], mapped['target_id'], mapped['relation_type'])
            if key not in links:
                mapped['id'] = insert(c, 'memory_links', mapped)
                links[key] = mapped
                changes['added_links'] += 1
            elif version(mapped) > version(links[key]):
                update(c, 'memory_links', links[key]['id'], mapped)
                links[key] = dict(mapped, id=links[key]['id'])
                changes['updated_links'] += 1
        items = {(r['scenario_id'], r['memory_id']): r for r in existing['scenario_items']}
        for row in incoming['scenario_items']:
            if row['scenario_id'] not in scenario_map or row['memory_id'] not in mem_map:
                quarantine('scenario_items', row)
                continue
            mapped = dict(row, scenario_id=scenario_map[row['scenario_id']], memory_id=mem_map[row['memory_id']])
            key = (mapped['scenario_id'], mapped['memory_id'])
            if key not in items:
                mapped['id'] = insert(c, 'scenario_items', mapped)
                items[key] = mapped
                changes['added_items'] += 1
            elif (mapped.get('relevance_score') or 0) > (items[key].get('relevance_score') or 0):
                c.execute('UPDATE scenario_items SET relevance_score=? WHERE id=?', (mapped['relevance_score'], items[key]['id']))
                items[key]['relevance_score'] = mapped['relevance_score']
                changes['updated_items'] += 1
        if orphan_counts(c) != before_orphans:
            raise RuntimeError('Unexpected change in existing orphan references')
        if changes['added_memories'] or changes['updated_memories']:
            c.execute("INSERT INTO memories_fts(memories_fts) VALUES('rebuild')")
        try:
            c.execute("INSERT INTO memories_fts(memories_fts, rank) VALUES('integrity-check', 1)")
        except sqlite3.DatabaseError:
            c.execute("INSERT INTO memories_fts(memories_fts) VALUES('rebuild')")
            c.execute("INSERT INTO memories_fts(memories_fts, rank) VALUES('integrity-check', 1)")
        if c.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise RuntimeError('Merged database failed quick_check')
        c.commit()
        return dict(changes, **summary_rows({t: read_rows(c, t) for t in TABLES}))
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()
