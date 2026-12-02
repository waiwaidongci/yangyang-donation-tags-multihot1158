"""Business rules for tag reconciliation, robust picking, quarantine and readback."""
from src.database import pool
from src.domain import tag_picking, tag_station
from src.domain.tag_picking import ORIGINAL, PICKED, QUARANTINED, RETURNED, SUPPLEMENT
from src.errors import Problem
from src.models import audit, tag_ledger, tag_stations


def _audit(conn, actor_id, action, resource, details):
    audit.record(conn, actor_id, action, str(resource), details)


def _split(raw):
    try:
        return tag_station._split_tags(raw)
    except tag_station.TagStationError as error:
        raise Problem(422, "invalid_tags", str(error)) from None


def _require_station(conn, station_id, lock=False):
    station = tag_stations.get_station(conn, station_id, lock=lock)
    if station is None:
        raise Problem(404, "station_missing", "Tag station was not found.")
    return station


def create_station(data, actor_id):
    try:
        tag_station.validate_vocabulary(data.local_vocab, data.central_vocab)
    except tag_station.TagStationError as error:
        raise Problem(422, "invalid_vocabulary", str(error)) from None
    with pool.connection() as conn:
        if tag_stations.get_station_by_code(conn, data.code) is not None:
            raise Problem(409, "station_code_conflict", "That station code is already registered.")
        station = tag_stations.create_station(
            conn, data.code, data.name, sorted(data.local_vocab), sorted(data.central_vocab),
        )
        _audit(conn, actor_id, "tag_station.created", station["id"], {"code": data.code})
        return station


def list_stations():
    with pool.connection() as conn:
        return tag_stations.list_stations(conn)


def add_double_record(station_id, data, actor_id):
    with pool.connection() as conn:
        # Row lock: a late double-signed record and a concurrent pick cannot interleave.
        station = _require_station(conn, station_id, lock=True)
        try:
            tag_station.parse_record(
                data.local_tags, data.central_tags,
                station["local_vocab"], station["central_vocab"],
            )
        except tag_station.TagStationError as error:
            raise Problem(422, "invalid_double_record", str(error)) from None
        record = tag_stations.add_double_record(
            conn, station_id, data.garment_ref, data.local_tags, data.central_tags,
        )
        _audit(conn, actor_id, "tag_double_record.added", station_id,
               {"sequence": record["sequence"], "garment_ref": data.garment_ref})
        return record


def _reevaluate_active_picks(conn, station, fit):
    """Quarantine picked garments that fail the requisition under every new mapping."""
    quarantined = []
    for pick in tag_ledger.active_picks_by_garment(conn, station["id"]):
        garment = tag_ledger.get_garment(conn, pick["garment_id"], lock=True)
        requisition = tag_ledger.get_requisition(conn, pick["requisition_id"])
        required = _split(requisition["required_tags"])
        local = _split(garment["local_tags"])
        still_ok = (
            garment["size_band"] == requisition["size_band"]
            and tag_station.eligible_under_all(local, required, fit)
        )
        if not still_ok:
            tag_ledger.supersede_active(conn, garment["id"])
            tag_ledger.set_garment_state(conn, garment["id"], QUARANTINED, f"mapping_v{fit['version']}")
            quarantined.append({"garment_id": garment["id"], "requisition_id": requisition["id"]})
    return quarantined


def refit(station_id, actor_id):
    with pool.connection() as conn:
        station = _require_station(conn, station_id, lock=True)
        rows = tag_stations.double_records(conn, station_id)
        records = [
            tag_station.parse_record(
                row["local_tags"], row["central_tags"],
                station["local_vocab"], station["central_vocab"],
            )
            for row in rows
        ]
        try:
            fit = tag_station.fit_mappings(
                records, station["local_vocab"], station["central_vocab"],
            )
        except tag_station.TagStationError as error:
            raise Problem(422, "fit_rejected", str(error)) from None
        version = station["fit_version"] + 1
        fit["version"] = version
        tag_stations.save_fit(conn, station_id, version, fit)
        quarantined = _reevaluate_active_picks(conn, station, fit)
        _audit(conn, actor_id, "tag_station.refit", station_id,
               {"version": version, "mappings": len(fit["mappings"]),
                "quarantined": [item["garment_id"] for item in quarantined]})
        return {
            "station_id": station_id, "version": version,
            "matched_garments": fit["matched_garments"], "record_count": fit["record_count"],
            "mappings": fit["mappings"], "quarantined": quarantined,
        }


def latest_fit(station_id):
    with pool.connection() as conn:
        _require_station(conn, station_id)
        fit = tag_stations.latest_fit(conn, station_id)
        if fit is None:
            raise Problem(409, "fit_missing", "Fit the station mapping from double-signed records first.")
        return fit


def add_garment(station_id, data, actor_id):
    with pool.connection() as conn:
        station = _require_station(conn, station_id)
        local = _split(data.local_tags)
        unknown = local - set(station["local_vocab"])
        if unknown:
            raise Problem(422, "unknown_local_tag", f"Tag outside the station vocabulary: {sorted(unknown)}.")
        if tag_ledger.get_garment(conn, data.id) is not None:
            raise Problem(409, "garment_conflict", "That garment id is already registered.")
        garment = tag_ledger.add_garment(conn, data.id, station_id, data.size_band, data.local_tags)
        _audit(conn, actor_id, "tag_garment.registered", data.id, {"station_id": str(station_id)})
        return garment


def list_garments(station_id):
    with pool.connection() as conn:
        _require_station(conn, station_id)
        return tag_ledger.station_garments(conn, station_id)


def add_requisition(station_id, data, actor_id):
    with pool.connection() as conn:
        station = _require_station(conn, station_id)
        required = _split(data.required_tags)
        unknown = required - set(station["central_vocab"])
        if unknown:
            raise Problem(422, "unknown_approved_tag", f"Tag outside the approved vocabulary: {sorted(unknown)}.")
        if tag_ledger.get_requisition(conn, data.id) is not None:
            raise Problem(409, "requisition_conflict", "That requisition id is already registered.")
        requisition = tag_ledger.add_requisition(
            conn, data.id, station_id, data.size_band, data.required_tags, data.location,
        )
        _audit(conn, actor_id, "tag_requisition.opened", data.id, {"station_id": str(station_id)})
        return requisition


def list_requisitions(station_id):
    with pool.connection() as conn:
        _require_station(conn, station_id)
        return tag_ledger.list_requisitions(conn, station_id)


def _garment_view(rows):
    return {
        row["id"]: {
            "station_id": row["station_id"], "size_band": row["size_band"],
            "state": row["state"], "local_tags": _split(row["local_tags"]),
        }
        for row in rows
    }


def pick(station_id, requisition_id, actor_id):
    with pool.connection() as conn:
        # Locking the station serializes picks against late records and refits.
        station = _require_station(conn, station_id, lock=True)
        requisition = tag_ledger.get_requisition(conn, requisition_id, lock=True)
        if requisition is None or requisition["station_id"] != station["id"]:
            raise Problem(404, "requisition_missing", "Requisition was not found at this station.")
        fit_row = tag_stations.require_fit(conn, station_id)
        fit = {"mappings": fit_row["mappings"]}
        existing = tag_ledger.allocations_for(conn, requisition_id)
        if any(row["active"] for row in existing):
            raise Problem(409, "requisition_served", "The requisition already has an active pick.")
        basis = SUPPLEMENT if existing else ORIGINAL

        garments = _garment_view(tag_ledger.station_garments(conn, station_id))
        busy = {row["garment_id"] for row in tag_ledger.active_picks_by_garment(conn, station_id)}
        required = _split(requisition["required_tags"])
        garment_id = tag_picking.choose_pick(
            garments, required, {station_id: fit}, requisition["size_band"], busy=busy,
        )
        if garment_id is None:
            raise Problem(409, "no_eligible_stock", "No remaining garment satisfies every required tag under all mappings.")

        sequence = tag_ledger.next_allocation_sequence(conn, requisition_id)
        tag_ledger.add_allocation(
            conn, requisition_id, garment_id, basis, sequence, fit_row["version"],
        )
        tag_ledger.set_garment_state(conn, garment_id, PICKED)
        _audit(conn, actor_id, "tag_pick.confirmed", requisition_id,
               {"garment_id": garment_id, "basis": basis, "fit_version": fit_row["version"]})
        return {
            "requisition_id": requisition_id, "garment_id": garment_id,
            "station_id": station_id, "basis": basis, "sequence": sequence,
            "fit_version": fit_row["version"], "state": PICKED,
        }


def accept_return(station_id, garment_id, actor_id):
    with pool.connection() as conn:
        _require_station(conn, station_id, lock=True)
        garment = tag_ledger.get_garment(conn, garment_id, lock=True)
        if garment is None or garment["station_id"] != station_id:
            raise Problem(404, "garment_missing", "Garment was not found at this station.")
        try:
            tag_picking.accept_return({garment_id: {"state": garment["state"]}}, garment_id)
        except tag_picking.PickingError as error:
            raise Problem(409, "return_rejected", str(error)) from None
        tag_ledger.set_garment_state(conn, garment_id, RETURNED)
        _audit(conn, actor_id, "tag_garment.return_accepted", garment_id, {"station_id": str(station_id)})
        return tag_ledger.get_garment(conn, garment_id)


def readback(station_id, requisition_id):
    with pool.connection() as conn:
        _require_station(conn, station_id)
        requisition = tag_ledger.get_requisition(conn, requisition_id)
        if requisition is None or requisition["station_id"] != station_id:
            raise Problem(404, "requisition_missing", "Requisition was not found at this station.")
        rows = tag_ledger.allocations_for(conn, requisition_id)
        snapshot = tag_picking.readback(
            {requisition_id: [
                {"garment_id": row["garment_id"], "kind": row["basis"], "sequence": row["sequence"],
                 "station_id": row["station_id"], "fit_version": row["fit_version"]}
                for row in rows
            ]},
            requisition_id,
        )
        active = next((row for row in rows if row["active"]), None)
        return {**snapshot, "active": active}
