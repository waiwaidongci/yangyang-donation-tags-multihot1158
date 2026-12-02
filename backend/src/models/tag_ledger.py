"""Persistence for garments, requisitions and the pick allocation ledger."""
from uuid import uuid4


def add_garment(conn, garment_id, station_id, size_band, local_tags):
    return conn.execute(
        """INSERT INTO tag_garments(id,station_id,size_band,local_tags)
        VALUES (%s,%s,%s,%s)
        RETURNING id, station_id, size_band, local_tags, state, quarantine_reason, created_at""",
        (garment_id, station_id, size_band, local_tags),
    ).fetchone()


def get_garment(conn, garment_id, lock=False):
    statement = "SELECT * FROM tag_garments WHERE id=%s FOR UPDATE" if lock else "SELECT * FROM tag_garments WHERE id=%s"
    return conn.execute(statement, (garment_id,)).fetchone()


def station_garments(conn, station_id):
    return conn.execute(
        "SELECT id, station_id, size_band, local_tags, state, quarantine_reason "
        "FROM tag_garments WHERE station_id=%s ORDER BY id",
        (station_id,),
    ).fetchall()


def set_garment_state(conn, garment_id, state, reason=None):
    if reason is None:
        conn.execute("UPDATE tag_garments SET state=%s, quarantine_reason=NULL WHERE id=%s", (state, garment_id))
    else:
        conn.execute(
            "UPDATE tag_garments SET state=%s, quarantine_reason=%s WHERE id=%s",
            (state, reason, garment_id),
        )


def add_requisition(conn, requisition_id, station_id, size_band, required_tags, location):
    return conn.execute(
        """INSERT INTO tag_requisitions(id,station_id,size_band,required_tags,location)
        VALUES (%s,%s,%s,%s,%s)
        RETURNING id, station_id, size_band, required_tags, location, created_at""",
        (requisition_id, station_id, size_band, required_tags, location),
    ).fetchone()


def get_requisition(conn, requisition_id, lock=False):
    statement = "SELECT * FROM tag_requisitions WHERE id=%s FOR UPDATE" if lock else "SELECT * FROM tag_requisitions WHERE id=%s"
    return conn.execute(statement, (requisition_id,)).fetchone()


def list_requisitions(conn, station_id=None):
    if station_id is None:
        return conn.execute(
            "SELECT id, station_id, size_band, required_tags, location, created_at "
            "FROM tag_requisitions ORDER BY created_at DESC, id DESC LIMIT 200"
        ).fetchall()
    return conn.execute(
        "SELECT id, station_id, size_band, required_tags, location, created_at "
        "FROM tag_requisitions WHERE station_id=%s ORDER BY created_at DESC, id DESC LIMIT 200",
        (station_id,),
    ).fetchall()


def next_allocation_sequence(conn, requisition_id):
    row = conn.execute(
        "SELECT coalesce(max(sequence), 0) + 1 AS next FROM tag_allocations WHERE requisition_id=%s",
        (requisition_id,),
    ).fetchone()
    return row["next"]


def add_allocation(conn, requisition_id, garment_id, basis, sequence, fit_version):
    return conn.execute(
        """INSERT INTO tag_allocations(id,requisition_id,garment_id,basis,sequence,fit_version)
        VALUES (%s,%s,%s,%s,%s,%s)
        RETURNING id, requisition_id, garment_id, basis, sequence, fit_version, active, created_at""",
        (uuid4(), requisition_id, garment_id, basis, sequence, fit_version),
    ).fetchone()


def supersede_active(conn, garment_id):
    conn.execute("UPDATE tag_allocations SET active=false WHERE garment_id=%s AND active", (garment_id,))


def allocations_for(conn, requisition_id):
    return conn.execute(
        "SELECT a.id, a.requisition_id, a.garment_id, a.basis, a.sequence, a.fit_version, a.active, a.created_at, "
        "g.station_id FROM tag_allocations a JOIN tag_garments g ON g.id=a.garment_id "
        "WHERE a.requisition_id=%s ORDER BY a.sequence",
        (requisition_id,),
    ).fetchall()


def active_pick(conn, requisition_id):
    return conn.execute(
        "SELECT * FROM tag_allocations WHERE requisition_id=%s AND active ORDER BY sequence DESC LIMIT 1",
        (requisition_id,),
    ).fetchone()


def active_picks_by_garment(conn, station_id):
    return conn.execute(
        "SELECT a.garment_id, a.requisition_id, a.basis, a.sequence, a.fit_version "
        "FROM tag_allocations a JOIN tag_garments g ON g.id=a.garment_id "
        "WHERE a.active AND g.station_id=%s ORDER BY a.sequence",
        (station_id,),
    ).fetchall()
