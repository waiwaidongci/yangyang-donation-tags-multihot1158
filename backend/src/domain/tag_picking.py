"""Pick ledger rules for reconciled paper-tag stations.

State is passed in and returned as plain dictionaries so the module stays free of
database concerns. A garment may be ``available``, ``picked`` (committed to a
requisition), ``quarantined`` (pulled because a later mapping made it unusable)
or ``returned`` (accepted back into stock after inspection and reusable).

Requisitions only receive garments that satisfy *all* required approved tags
under every retained best mapping of the station. When a picked garment becomes
unusable it is quarantined and the requisition is re-served from remaining stock;
the quarantined garment can only be dispatched again after inspection accepts it.
"""
from .tag_station import eligible_under_all

AVAILABLE = "available"
PICKED = "picked"
QUARANTINED = "quarantined"
RETURNED = "returned"
USABLE_STATES = (AVAILABLE, RETURNED)

ORIGINAL = "original"
SUPPLEMENT = "supplement"


class PickingError(ValueError):
    """Raised when a pick ledger transition is invalid."""


def eligible_garments(garments, required_central, fits, size_band=None):
    """Garment ids that meet the required approved tags under all best mappings.

    ``garments`` maps id to ``{"station_id", "size_band", "state", "local_tags"}``.
    ``fits`` maps station id to a fit result as produced by :mod:`tag_station`.
    """
    required = frozenset(required_central)
    result = []
    for garment_id, garment in garments.items():
        if garment["state"] not in USABLE_STATES:
            continue
        if size_band is not None and garment["size_band"] != size_band:
            continue
        fit = fits.get(garment["station_id"])
        if fit is None:
            continue
        if eligible_under_all(garment["local_tags"], required, fit):
            result.append(garment_id)
    return sorted(result)


def choose_pick(garments, required_central, fits, size_band=None, busy=()):
    """Deterministically select one usable, uncommitted eligible garment."""
    busy = set(busy)
    candidates = [
        garment_id
        for garment_id in eligible_garments(garments, required_central, fits, size_band)
        if garment_id not in busy
    ]
    return candidates[0] if candidates else None


def confirm_pick(garments, allocations, requisition_id, garment_id, basis, sequence):
    """Apply a confirmed pick, rejecting garments that are not currently usable."""
    garment = garments.get(garment_id)
    if garment is None:
        raise PickingError("Unknown garment.")
    if garment["state"] not in USABLE_STATES:
        raise PickingError("Garment is not available for dispatch.")
    if any(item["garment_id"] == garment_id for entries in allocations.values() for item in entries):
        raise PickingError("Garment is already committed to a requisition.")
    garment["state"] = PICKED
    allocations.setdefault(requisition_id, []).append(
        {"garment_id": garment_id, "kind": basis, "sequence": sequence,
         "station_id": garment["station_id"], "fit_version": garment.get("fit_version", 1)}
    )
    return garment_id


def quarantine_picked(garments, allocations, requisition_id, reason):
    """Quarantine every picked garment of a requisition that became unusable."""
    moved = []
    for entry in allocations.get(requisition_id, []):
        garment = garments[entry["garment_id"]]
        if garment["state"] == PICKED:
            garment["state"] = QUARANTINED
            garment["quarantine_reason"] = reason
            moved.append(entry["garment_id"])
    allocations[requisition_id] = [
        entry for entry in allocations[requisition_id] if entry["garment_id"] not in moved
    ]
    return moved


def accept_return(garments, garment_id):
    """Accept an inspected quarantined garment back into reusable stock."""
    garment = garments.get(garment_id)
    if garment is None:
        raise PickingError("Unknown garment.")
    if garment["state"] != QUARANTINED:
        raise PickingError("Only quarantined garments can be inspected back into stock.")
    garment["state"] = RETURNED
    garment.pop("quarantine_reason", None)
    return garment_id


def readback(allocations, requisition_id):
    """Return the original and supplementary pick basis for a requisition."""
    entries = sorted(allocations.get(requisition_id, []), key=lambda item: item["sequence"])
    return {
        "requisition_id": requisition_id,
        "original": [entry["garment_id"] for entry in entries if entry["kind"] == ORIGINAL],
        "supplements": [
            {"garment_id": entry["garment_id"], "station_id": entry["station_id"],
             "fit_version": entry["fit_version"], "sequence": entry["sequence"], "kind": entry["kind"]}
            for entry in entries if entry["kind"] == SUPPLEMENT
        ],
    }
