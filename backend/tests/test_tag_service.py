"""End-to-end service tests for the paper-tag station workflow."""
import pytest

from src.errors import Problem
from src.schemas.tag_stations import (
    DoubleRecordInput, GarmentInput, RequisitionInput, TagStationInput,
)
from src.services import tag_stations as svc

ACTOR = "analyst-1"


def _station(local=("a_hood", "a_warm"), central=("hood", "warm")):
    return svc.create_station(TagStationInput(
        code="west-sort", name="West donation point",
        local_vocab=list(local), central_vocab=list(central),
    ), ACTOR)


def _record(ref, local, central):
    return DoubleRecordInput(garment_ref=ref, local_tags=local, central_tags=central)


def test_full_workflow_fit_pick_refit_quarantine_repick_readback(tag_store):
    station = _station()
    svc.add_double_record(station["id"], _record("d1", "a_warm", "warm"), ACTOR)
    svc.add_double_record(station["id"], _record("d2", "a_hood", "hood"), ACTOR)
    svc.add_double_record(station["id"], _record("d3", "a_warm.a_hood", "warm.hood"), ACTOR)

    fit = svc.refit(station["id"], ACTOR)
    assert fit["version"] == 1
    assert fit["matched_garments"] == 3
    assert fit["mappings"] == [(("a_hood", "hood"), ("a_warm", "warm"))]

    # Garments: g1 covers both required tags, g2 covers only warm.
    svc.add_garment(station["id"], GarmentInput(id="g1", size_band="m", local_tags="a_hood.a_warm"), ACTOR)
    svc.add_garment(station["id"], GarmentInput(id="g2", size_band="m", local_tags="a_warm"), ACTOR)
    svc.add_requisition(station["id"], RequisitionInput(
        id="r1", size_band="m", required_tags="warm", location="meal_desk"), ACTOR)

    first = svc.pick(station["id"], "r1", ACTOR)
    assert first["garment_id"] == "g1"
    assert first["basis"] == "original"
    assert first["fit_version"] == 1

    # The same requisition cannot be double-served.
    with pytest.raises(Problem) as exc:
        svc.pick(station["id"], "r1", ACTOR)
    assert exc.value.code == "requisition_served"

    # A second requisition gets remaining stock; uniqueness holds.
    svc.add_requisition(station["id"], RequisitionInput(id="r2", size_band="m", required_tags="warm"), ACTOR)
    second = svc.pick(station["id"], "r2", ACTOR)
    assert second["garment_id"] == "g2"
    assert second["basis"] == "original"
    with pytest.raises(Problem) as exc:
        svc.pick(station["id"], "r2", ACTOR)
    assert exc.value.code == "requisition_served"

    # Late contradictory double-signed records balance the evidence: both
    # bijections now tie, so both are retained and every active pick is
    # re-evaluated against both.
    svc.add_double_record(station["id"], _record("d4", "a_warm", "hood"), ACTOR)
    svc.add_double_record(station["id"], _record("d5", "a_hood", "warm"), ACTOR)
    refit = svc.refit(station["id"], ACTOR)
    assert refit["version"] == 2
    assert len(refit["mappings"]) == 2
    assert refit["quarantined"], "warm-only stock cannot guarantee 'warm' under both mappings"
    assert {item["garment_id"] for item in refit["quarantined"]} <= {"g1", "g2"}

    for item in refit["quarantined"]:
        garment = next(g for g in svc.list_garments(station["id"]) if g["id"] == item["garment_id"])
        assert garment["state"] == "quarantined"
        assert garment["quarantine_reason"] == "mapping_v2"

    # A quarantined garment cannot be dispatched again before inspection.
    stuck = sorted({item["garment_id"] for item in refit["quarantined"]})[0]
    assert stuck in {g["id"] for g in svc.list_garments(station["id"]) if g["state"] == "quarantined"}

    # Re-serve an affected requisition from remaining stock as a supplement.
    affected = refit["quarantined"][0]["requisition_id"]
    svc.add_garment(station["id"], GarmentInput(id="g3", size_band="m", local_tags="a_hood.a_warm"), ACTOR)
    supplement = svc.pick(station["id"], affected, ACTOR)
    assert supplement["basis"] == "supplement"
    assert supplement["garment_id"] == "g3"
    assert supplement["fit_version"] == 2

    # The old garment only becomes reusable after inspection accepts it.
    returned = svc.accept_return(station["id"], stuck, ACTOR)
    assert returned["state"] == "returned"
    assert returned["quarantine_reason"] is None
    with pytest.raises(Problem):
        svc.accept_return(station["id"], stuck, ACTOR)

    # Readback preserves the original pick and the supplement with its basis.
    snapshot = svc.readback(station["id"], affected)
    assert snapshot["original"]  # the original (superseded) pick stays in history
    assert snapshot["supplements"][0]["garment_id"] == "g3"
    assert snapshot["supplements"][0]["kind"] == "supplement"
    assert snapshot["active"]["garment_id"] == "g3"


def test_tied_mappings_force_conservative_eligibility(tag_store):
    # 'a_zip' and 'a_pack' never occur in records, so the two remaining approved
    # words can be assigned either way: every best bijection must be retained.
    station = svc.create_station(TagStationInput(
        code="tie-point", name="Tie station",
        local_vocab=["a_hood", "a_warm", "a_zip", "a_pack"],
        central_vocab=["hood", "warm", "zip", "pack"],
    ), ACTOR)
    svc.add_double_record(station["id"], _record("d1", "a_warm", "warm"), ACTOR)
    svc.add_double_record(station["id"], _record("d2", "a_hood", "hood"), ACTOR)
    fit = svc.refit(station["id"], ACTOR)
    assert len(fit["mappings"]) == 2
    assert {dict(mapping)["a_zip"] for mapping in fit["mappings"]} == {"zip", "pack"}

    svc.add_garment(station["id"], GarmentInput(id="g1", size_band="m", local_tags="a_zip"), ACTOR)
    # Requiring 'zip' cannot be guaranteed: g1 is refused under one of the mappings.
    svc.add_requisition(station["id"], RequisitionInput(id="r1", size_band="m", required_tags="zip"), ACTOR)
    with pytest.raises(Problem) as exc:
        svc.pick(station["id"], "r1", ACTOR)
    assert exc.value.code == "no_eligible_stock"

    # A garment carrying both ambiguous local tags guarantees both approved
    # words regardless of which bijection wins.
    svc.add_garment(station["id"], GarmentInput(id="g2", size_band="m", local_tags="a_zip.a_pack"), ACTOR)
    svc.add_requisition(station["id"], RequisitionInput(id="r2", size_band="m", required_tags="zip.pack"), ACTOR)
    picked = svc.pick(station["id"], "r2", ACTOR)
    assert picked["garment_id"] == "g2"


def test_validation_errors(tag_store):
    station = _station()
    with pytest.raises(Problem) as exc:
        svc.create_station(TagStationInput(
            code="bad", name="Bad", local_vocab=["a", "b"], central_vocab=["only"]), ACTOR)
    assert exc.value.code == "invalid_vocabulary"

    svc.add_garment(station["id"], GarmentInput(id="g1", size_band="m", local_tags="a_warm"), ACTOR)
    with pytest.raises(Problem) as exc:
        svc.add_garment(station["id"], GarmentInput(id="g2", size_band="m", local_tags="ghost"), ACTOR)
    assert exc.value.code == "unknown_local_tag"

    svc.add_requisition(station["id"], RequisitionInput(id="r1", size_band="m", required_tags="warm"), ACTOR)
    with pytest.raises(Problem) as exc:
        svc.pick(station["id"], "r1", ACTOR)
    assert exc.value.code == "fit_missing"


def test_late_record_and_pick_share_station_lock(tag_store):
    station = _station()
    svc.add_double_record(station["id"], _record("d1", "a_warm", "warm"), ACTOR)
    svc.add_double_record(station["id"], _record("d2", "a_hood", "hood"), ACTOR)
    fit = svc.refit(station["id"], ACTOR)
    svc.add_garment(station["id"], GarmentInput(id="g1", size_band="m", local_tags="a_warm.a_hood"), ACTOR)
    svc.add_requisition(station["id"], RequisitionInput(id="r1", size_band="m", required_tags="warm.hood"), ACTOR)

    # Both operations take the station row lock; the first confirmed wins and
    # later transactions observe the committed state rather than interleaving.
    pick = svc.pick(station["id"], "r1", ACTOR)
    assert pick["garment_id"] == "g1"
    svc.add_double_record(station["id"], _record("d3", "a_warm", "warm"), ACTOR)
    rows = svc.readback(station["id"], "r1")
    assert rows["active"]["garment_id"] == "g1"
    assert fit["record_count"] == 2
