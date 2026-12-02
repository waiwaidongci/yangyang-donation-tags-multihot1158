"""In-memory stand-ins for the PostgreSQL connection used by service tests."""
import os
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

os.environ.setdefault("JWT_SECRET", "test-secret-which-is-long-enough-for-validation-0123456789")


def _now():
    return datetime.now(timezone.utc)


class FakeConn:
    def __init__(self, store):
        self.store = store

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, args=()):
        store = self.store
        compact = " ".join(sql.split())

        if compact.startswith("INSERT INTO audit_events"):
            store.audit_events.append(dict(zip(
                ("actor_id", "action", "resource", "details"), args)))
            return Cursor([])

        if compact.startswith("INSERT INTO tag_stations"):
            row = dict(zip(("id", "code", "name", "local_vocab", "central_vocab"), args))
            # Real psycopg decodes jsonb back to plain Python containers;
            # the model layer hands us Jsonb wrappers, so unwrap their .obj.
            row["local_vocab"] = list(getattr(row["local_vocab"], "obj", row["local_vocab"]))
            row["central_vocab"] = list(getattr(row["central_vocab"], "obj", row["central_vocab"]))
            row.update(record_seq=0, fit_version=0, created_at=_now())
            store.tag_stations[row["id"]] = row
            return Cursor([row])

        if compact.startswith("SELECT * FROM tag_stations WHERE id=%s FOR UPDATE"):
            return Cursor([store.tag_stations.get(args[0])] if args[0] in store.tag_stations else [])
        if compact.startswith("SELECT * FROM tag_stations WHERE id=%s"):
            row = store.tag_stations.get(args[0])
            return Cursor([row] if row else [])
        if compact.startswith("SELECT * FROM tag_stations WHERE code=%s"):
            return Cursor([r for r in store.tag_stations.values() if r["code"] == args[0]])
        if compact.startswith("SELECT id, code, name, local_vocab, central_vocab, record_seq"):
            return Cursor(sorted(store.tag_stations.values(), key=lambda r: r["code"]))

        if compact.startswith("INSERT INTO tag_double_records"):
            station = store.tag_stations[args[1]]
            row = {
                "id": args[0], "station_id": args[1], "sequence": station["record_seq"],
                "garment_ref": args[2], "local_tags": args[3], "central_tags": args[4],
                "created_at": _now(),
            }
            store.tag_double_records.append(row)
            station["record_seq"] += 1
            return Cursor([row])

        if compact.startswith("SELECT garment_ref, local_tags, central_tags FROM tag_double_records"):
            rows = [r for r in store.tag_double_records if r["station_id"] == args[0]]
            return Cursor(sorted(rows, key=lambda r: r["sequence"]))

        if compact.startswith("INSERT INTO tag_mapping_fits"):
            store.tag_mapping_fits.append(dict(zip(
                ("station_id", "version", "mappings", "matched_garments", "record_count"), args)))
            store.tag_mapping_fits[-1]["mappings"] = list(
                getattr(store.tag_mapping_fits[-1]["mappings"], "obj",
                        store.tag_mapping_fits[-1]["mappings"]))
            store.tag_mapping_fits[-1]["created_at"] = _now()
            return Cursor([])
        if compact.startswith("UPDATE tag_stations SET fit_version=%s"):
            store.tag_stations[args[1]]["fit_version"] = args[0]
            return Cursor([])
        if compact.startswith("UPDATE tag_stations SET record_seq=record_seq+1"):
            store.tag_stations[args[0]]["record_seq"] += 1
            return Cursor([])
        if compact.startswith("SELECT * FROM tag_mapping_fits"):
            rows = [r for r in store.tag_mapping_fits if r["station_id"] == args[0]]
            return Cursor(sorted(rows, key=lambda r: -r["version"])[:1])

        if compact.startswith("INSERT INTO tag_garments"):
            row = dict(zip(("id", "station_id", "size_band", "local_tags"), args))
            row.update(state="available", quarantine_reason=None, created_at=_now())
            store.tag_garments[row["id"]] = row
            return Cursor([row])
        if compact.startswith("SELECT * FROM tag_garments WHERE id=%s FOR UPDATE") or \
                compact.startswith("SELECT * FROM tag_garments WHERE id=%s"):
            row = store.tag_garments.get(args[0])
            return Cursor([row] if row else [])
        if compact.startswith("SELECT id, station_id, size_band, local_tags, state, quarantine_reason"):
            rows = [r for r in store.tag_garments.values() if r["station_id"] == args[0]]
            return Cursor(sorted(rows, key=lambda r: r["id"]))
        if compact.startswith("UPDATE tag_garments SET state=%s, quarantine_reason=NULL"):
            store.tag_garments[args[1]].update(state=args[0], quarantine_reason=None)
            return Cursor([])
        if compact.startswith("UPDATE tag_garments SET state=%s, quarantine_reason=%s"):
            store.tag_garments[args[2]].update(state=args[0], quarantine_reason=args[1])
            return Cursor([])

        if compact.startswith("INSERT INTO tag_requisitions"):
            row = dict(zip(("id", "station_id", "size_band", "required_tags", "location"), args))
            row["created_at"] = _now()
            store.tag_requisitions[row["id"]] = row
            return Cursor([row])
        if compact.startswith("SELECT * FROM tag_requisitions WHERE id=%s FOR UPDATE") or \
                compact.startswith("SELECT * FROM tag_requisitions WHERE id=%s"):
            row = store.tag_requisitions.get(args[0])
            return Cursor([row] if row else [])
        if "FROM tag_requisitions WHERE station_id=%s" in compact:
            rows = [r for r in store.tag_requisitions.values() if r["station_id"] == args[0]]
            return Cursor(sorted(rows, key=lambda r: r["created_at"], reverse=True)[:200])

        if compact.startswith("SELECT coalesce(max(sequence)"):
            rows = [r for r in store.tag_allocations if r["requisition_id"] == args[0]]
            return Cursor([{"next": max((r["sequence"] for r in rows), default=0) + 1}])
        if compact.startswith("INSERT INTO tag_allocations"):
            row = dict(zip(("id", "requisition_id", "garment_id", "basis", "sequence", "fit_version"), args))
            row.update(active=True, created_at=_now())
            store.tag_allocations.append(row)
            return Cursor([row])
        if compact.startswith("UPDATE tag_allocations SET active=false"):
            for row in store.tag_allocations:
                if row["garment_id"] == args[0] and row["active"]:
                    row["active"] = False
            return Cursor([])
        if compact.startswith("SELECT a.id, a.requisition_id"):
            rows = [r for r in store.tag_allocations if r["requisition_id"] == args[0]]
            enriched = []
            for row in sorted(rows, key=lambda r: r["sequence"]):
                copy = dict(row)
                copy["station_id"] = store.tag_garments[row["garment_id"]]["station_id"]
                enriched.append(copy)
            return Cursor(enriched)
        if compact.startswith("SELECT * FROM tag_allocations WHERE requisition_id=%s AND active"):
            rows = [r for r in store.tag_allocations if r["requisition_id"] == args[0] and r["active"]]
            return Cursor(sorted(rows, key=lambda r: -r["sequence"])[:1])
        if compact.startswith("SELECT a.garment_id, a.requisition_id"):
            rows = []
            for row in store.tag_allocations:
                if not row["active"]:
                    continue
                garment = store.tag_garments[row["garment_id"]]
                if garment["station_id"] == args[0]:
                    rows.append(dict(row))
            return Cursor(sorted(rows, key=lambda r: r["sequence"]))

        raise AssertionError(f"Unsupported SQL: {compact}")


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class FakePool:
    def __init__(self, store):
        self.store = store

    def connection(self):
        return FakeConn(self.store)


@pytest.fixture
def tag_store(monkeypatch):
    store = SimpleNamespace(
        tag_stations={}, tag_double_records=[], tag_mapping_fits=[],
        tag_garments={}, tag_requisitions={}, tag_allocations=[], audit_events=[],
    )
    from src.services import tag_stations as service
    from src.models import tag_stations as station_model, tag_ledger

    monkeypatch.setattr(service.pool, "connection", FakePool(store).connection)
    monkeypatch.setattr(station_model, "uuid4", lambda: uuid4())
    monkeypatch.setattr(tag_ledger, "uuid4", lambda: uuid4())
    return store
