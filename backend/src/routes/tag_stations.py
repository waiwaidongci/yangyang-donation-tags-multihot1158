"""HTTP routes for paper-tag reconciliation and the pick ledger."""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from src.enums import Role
from src.schemas.tag_stations import (
    DoubleRecordInput, DoubleRecordItem, FitItem, GarmentInput, GarmentItem,
    PickResult, ReadbackItem, RefitItem, RequisitionInput, RequisitionItem,
    TagStationInput, TagStationItem,
)
from src.security import current_user, require
from src.services import tag_stations

router = APIRouter(prefix="/tag-stations", tags=["Paper-tag stations"])
Analyst = Annotated[dict, Depends(require(Role.ANALYST))]
Reader = Annotated[dict, Depends(current_user)]


@router.post("", response_model=TagStationItem, status_code=201)
def create_station(data: TagStationInput, user: Analyst):
    return tag_stations.create_station(data, user["id"])


@router.get("", response_model=list[TagStationItem])
def list_stations(_user: Reader):
    return tag_stations.list_stations()


@router.post("/{station_id}/double-records", response_model=DoubleRecordItem, status_code=201)
def add_double_record(station_id: UUID, data: DoubleRecordInput, user: Analyst):
    return tag_stations.add_double_record(station_id, data, user["id"])


@router.post("/{station_id}/fit", response_model=RefitItem)
def refit(station_id: UUID, user: Analyst):
    return tag_stations.refit(station_id, user["id"])


@router.get("/{station_id}/fit", response_model=FitItem)
def latest_fit(station_id: UUID, _user: Reader):
    return tag_stations.latest_fit(station_id)


@router.post("/{station_id}/garments", response_model=GarmentItem, status_code=201)
def add_garment(station_id: UUID, data: GarmentInput, user: Analyst):
    return tag_stations.add_garment(station_id, data, user["id"])


@router.get("/{station_id}/garments", response_model=list[GarmentItem])
def list_garments(station_id: UUID, _user: Reader):
    return tag_stations.list_garments(station_id)


@router.post("/{station_id}/requisitions", response_model=RequisitionItem, status_code=201)
def add_requisition(station_id: UUID, data: RequisitionInput, user: Analyst):
    return tag_stations.add_requisition(station_id, data, user["id"])


@router.get("/{station_id}/requisitions", response_model=list[RequisitionItem])
def list_requisitions(station_id: UUID, _user: Reader):
    return tag_stations.list_requisitions(station_id)


@router.post("/{station_id}/requisitions/{requisition_id}/pick", response_model=PickResult)
def pick(station_id: UUID, requisition_id: str, user: Analyst):
    return tag_stations.pick(station_id, requisition_id, user["id"])


@router.post("/{station_id}/garments/{garment_id}/accept-return", response_model=GarmentItem)
def accept_return(station_id: UUID, garment_id: str, user: Analyst):
    return tag_stations.accept_return(station_id, garment_id, user["id"])


@router.get("/{station_id}/requisitions/{requisition_id}/readback", response_model=ReadbackItem)
def readback(station_id: UUID, requisition_id: str, _user: Reader):
    return tag_stations.readback(station_id, requisition_id)
