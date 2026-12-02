"""Domain tests for paper-tag reconciliation and robust picking."""
import pytest

from src.domain.tag_picking import (
    AVAILABLE, ORIGINAL, PICKED, QUARANTINED, RETURNED, SUPPLEMENT, PickingError,
    accept_return, choose_pick, confirm_pick, eligible_garments, quarantine_picked, readback,
)
from src.domain.tag_station import (
    MAX_VOCAB, TagStationError, eligible_under_all, fit_mappings, parse_record,
    validate_vocabulary,
)


def test_fit_finds_unique_bijection():
    local = ["a_warm", "a_hood", "a_zip"]
    central = ["warm", "hood", "zip"]
    records = [
        (frozenset(["a_warm", "a_hood"]), frozenset(["warm", "hood"])),
        (frozenset(["a_zip"]), frozenset(["zip"])),
        (frozenset(["a_warm"]), frozenset(["warm"])),
    ]
    fit = fit_mappings(records, local, central)
    assert fit["matched_garments"] == 3
    assert fit["mappings"] == [
        (("a_hood", "hood"), ("a_warm", "warm"), ("a_zip", "zip"))
    ]


def test_fit_keeps_all_ties():
    # Two local tags never appear on the records, so swapping their approved
    # targets gives two equally good bijections.
    local = ["x", "y", "z"]
    central = ["alpha", "beta", "gamma"]
    records = [(frozenset(["z"]), frozenset(["gamma"]))]
    fit = fit_mappings(records, local, central)
    assert fit["matched_garments"] == 1
    assert len(fit["mappings"]) == 2
    for mapping in fit["mappings"]:
        assert dict(mapping)["z"] == "gamma"
    assert {dict(mapping)["x"] for mapping in fit["mappings"]} == {"alpha", "beta"}
    assert {dict(mapping)["y"] for mapping in fit["mappings"]} == {"alpha", "beta"}


def test_fit_maximises_consistency_with_noisy_record():
    local = ["p", "q"]
    central = ["one", "two"]
    records = [
        (frozenset(["p"]), frozenset(["one"])),
        (frozenset(["q"]), frozenset(["two"])),
        (frozenset(["p"]), frozenset(["two"])),  # contradicting record
    ]
    fit = fit_mappings(records, local, central)
    assert fit["matched_garments"] == 2
    assert fit["mappings"] == [(("p", "one"), ("q", "two"))]


def test_fit_empty_and_oversized_vocabularies_rejected():
    with pytest.raises(TagStationError):
        fit_mappings([], [], ["warm"])
    with pytest.raises(TagStationError):
        validate_vocabulary([f"t{i}" for i in range(MAX_VOCAB + 1)],
                            [f"c{i}" for i in range(MAX_VOCAB + 1)])
    with pytest.raises(TagStationError):
        validate_vocabulary(["a", "b"], ["only"])


def test_parse_record_dedupes_and_rejects_unknown_tags():
    local, central = validate_vocabulary(["a", "b"], ["x", "y"])
    assert parse_record("a.a.b", "x.y", local, central) == (frozenset(["a", "b"]), frozenset(["x", "y"]))
    assert parse_record("none", "none", local, central) == (frozenset(), frozenset())
    with pytest.raises(TagStationError):
        parse_record("a.c", "x", local, central)
    with pytest.raises(TagStationError):
        parse_record("Bad", "x", local, central)


def test_eligible_under_all_requires_every_best_mapping():
    fit = {"mappings": [
        (("a", "warm"), ("b", "hood")),
        (("a", "hood"), ("b", "warm")),
    ]}
    # No single garment carries both local tags, so no garment can guarantee
    # both required approved tags across the two mappings.
    assert not eligible_under_all(frozenset(["a"]), frozenset(["warm", "hood"]), fit)
    # One required tag guaranteed? With the swap, tag a alone guarantees nothing.
    assert not eligible_under_all(frozenset(["a"]), frozenset(["warm"]), fit)
    assert eligible_under_all(frozenset(["a", "b"]), frozenset(["warm", "hood"]), fit)


def test_eligible_under_all_rejects_out_of_vocabulary():
    fit = {"mappings": [(("a", "warm"),)]}
    assert not eligible_under_all(frozenset(["unknown"]), frozenset(["warm"]), fit)
    assert not eligible_under_all(frozenset(["a"]), frozenset(["ghost"]), fit)


def _station_world():
    fit = fit_mappings(
        [(frozenset(["a_warm"]), frozenset(["warm"])),
         (frozenset(["a_hood"]), frozenset(["hood"]))],
        ["a_hood", "a_warm"], ["hood", "warm"],
    )
    garments = {
        "g1": {"station_id": "west", "size_band": "m", "state": AVAILABLE,
               "local_tags": frozenset(["a_warm", "a_hood"]), "fit_version": 1},
        "g2": {"station_id": "west", "size_band": "m", "state": AVAILABLE,
               "local_tags": frozenset(["a_warm"]), "fit_version": 1},
        "g3": {"station_id": "west", "size_band": "l", "state": AVAILABLE,
               "local_tags": frozenset(["a_warm"]), "fit_version": 1},
    }
    return fit, garments


def test_eligible_garments_respects_tags_size_and_state():
    fit, garments = _station_world()
    fits = {"west": fit}
    assert eligible_garments(garments, ["warm", "hood"], fits, "m") == ["g1"]
    assert eligible_garments(garments, ["warm"], fits, "m") == ["g1", "g2"]
    assert eligible_garments(garments, ["warm"], fits, "l") == ["g3"]
    garments["g1"]["state"] = PICKED
    assert eligible_garments(garments, ["warm", "hood"], fits, "m") == []


def test_confirm_quarantine_reserve_and_readback():
    fit, garments = _station_world()
    fits = {"west": fit}
    allocations = {}
    first = choose_pick(garments, ["warm", "hood"], fits, "m")
    assert first == "g1"
    confirm_pick(garments, allocations, "req-1", first, ORIGINAL, sequence=1)
    assert garments["g1"]["state"] == PICKED

    # Double-committing the same garment is refused.
    with pytest.raises(PickingError):
        confirm_pick(garments, allocations, "req-2", "g1", ORIGINAL, sequence=1)

    # A later mapping invalidates g1: quarantine it and re-serve from stock.
    moved = quarantine_picked(garments, allocations, "req-1", "mapping_v2")
    assert moved == ["g1"]
    assert garments["g1"]["state"] == QUARANTINED
    assert allocations["req-1"] == []

    # Quarantined stock cannot be re-dispatched before inspection.
    assert choose_pick(garments, ["warm"], fits, "m", busy={"g2"}) is None
    with pytest.raises(PickingError):
        confirm_pick(garments, allocations, "req-1", "g1", SUPPLEMENT, sequence=2)

    accept_return(garments, "g1")
    assert garments["g1"]["state"] == RETURNED
    replacement = choose_pick(garments, ["warm"], fits, "m")
    confirm_pick(garments, allocations, "req-1", replacement, SUPPLEMENT, sequence=2)
    assert replacement == "g1"  # returned garment is usable again

    snapshot = readback(allocations, "req-1")
    assert snapshot["original"] == []
    assert snapshot["supplements"][0]["garment_id"] == "g1"
    assert snapshot["supplements"][0]["kind"] is not ORIGINAL


def test_accept_return_only_from_quarantine():
    _, garments = _station_world()
    with pytest.raises(PickingError):
        accept_return(garments, "g2")
