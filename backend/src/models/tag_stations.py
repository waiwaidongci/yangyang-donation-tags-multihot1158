"""Persistence for paper-tag stations, double-signed records and mapping fits."""
from uuid import uuid4

from psycopg.types.json import Jsonb


def create_station(conn, code, name, local_vocab, central_vocab):
    return conn.execute(
        """INSERT INTO tag_stations(id,code,name,local_vocab,central_vocab)
        VALUES (%s,%s,%s,%s,%s)
        RETURNING id, code, name, local_vocab, central_vocab, record_seq, fit_version, created_at""",
        (uuid4(), code, name, Jsonb(local_vocab), Jsonb(central_vocab)),
    ).fetchone()


def get_station(conn, station_id, lock=False):
    statement = "SELECT * FROM tag_stations WHERE id=%s FOR UPDATE" if lock else "SELECT * FROM tag_stations WHERE id=%s"
    return conn.execute(statement, (station_id,)).fetchone()


def get_station_by_code(conn, code):
    return conn.execute("SELECT * FROM tag_stations WHERE code=%s", (code,)).fetchone()


def list_stations(conn):
    return conn.execute(
        "SELECT id, code, name, local_vocab, central_vocab, record_seq, fit_version, created_at "
        "FROM tag_stations ORDER BY code"
    ).fetchall()


def add_double_record(conn, station_id, garment_ref, local_tags, central_tags):
    record = conn.execute(
        """INSERT INTO tag_double_records(id,station_id,sequence,garment_ref,local_tags,central_tags)
        SELECT %s, %s, record_seq, %s, %s, %s FROM tag_stations WHERE id=%s
        RETURNING id, station_id, sequence, garment_ref, local_tags, central_tags, created_at""",
        (uuid4(), station_id, garment_ref, local_tags, central_tags, station_id),
    ).fetchone()
    conn.execute("UPDATE tag_stations SET record_seq=record_seq+1 WHERE id=%s", (station_id,))
    return record


def double_records(conn, station_id):
    return conn.execute(
        "SELECT garment_ref, local_tags, central_tags FROM tag_double_records "
        "WHERE station_id=%s ORDER BY sequence",
        (station_id,),
    ).fetchall()


def save_fit(conn, station_id, version, fit):
    conn.execute(
        """INSERT INTO tag_mapping_fits(station_id,version,mappings,matched_garments,record_count)
        VALUES (%s,%s,%s,%s,%s)""",
        (station_id, version, Jsonb(fit["mappings"]), fit["matched_garments"], fit["record_count"]),
    )
    conn.execute("UPDATE tag_stations SET fit_version=%s WHERE id=%s", (version, station_id))


def latest_fit(conn, station_id):
    return conn.execute(
        "SELECT * FROM tag_mapping_fits WHERE station_id=%s ORDER BY version DESC LIMIT 1",
        (station_id,),
    ).fetchone()


def require_fit(conn, station_id):
    fit = latest_fit(conn, station_id)
    if fit is None:
        from src.errors import Problem
        raise Problem(409, "fit_missing", "Fit the station mapping from double-signed records first.")
    return fit
