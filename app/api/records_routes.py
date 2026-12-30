"""Master data: carriers, contracts, shipments, BOLs, company and partner firms.

Reads need any role, create/update needs reviewer, delete needs admin. Deletes
that would orphan dependent records are refused with 409 and say what depends
on the record. Edits refresh the Neo4j projection best-effort; audits read
PostgreSQL, so a stale projection never changes a decision.
"""

from __future__ import annotations

import re
import uuid
from datetime import date
from typing import Literal, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import Text, and_, case, cast, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dates import date_param, date_range, iso_date
from app.api.extra_charges import AgreedCharge, Service, one_term_per_type
from app.auth import AuthenticatedUser, current_tenant, require_manager, require_user, require_workspace_owner
from app.config import get_settings
from app.db.session import get_db
from app.models.db_models import (
    BillOfLading,
    Carrier,
    CarrierContract,
    Company,
    FreightBill,
    FreightBillLine,
    FreightBillStatus,
    PartnerFirm,
    Shipment,
)
from app.services.bill_lines import has_line
from app.services.bill_views import bill_summary
from app.services.graph_service import deferred_graph_refresh, refresh_graph

router = APIRouter(tags=["Records"])
settings = get_settings()

OPEN_EXCEPTION_STATUSES = (
    FreightBillStatus.awaiting_review,
    FreightBillStatus.disputed,
    FreightBillStatus.failed,
)
CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,9}$")
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
LANE_PATTERN = re.compile(r"^[A-Z]{3}-[A-Z]{3}$")


def page(items: list, total: int, limit: int, offset: int) -> dict:
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def _iso(value: str | None, field: str) -> str | None:
    if value in (None, ""):
        return None
    return iso_date(value, f"{field} must be a date (YYYY-MM-DD)")


def _record_id(value: str | None) -> str | None:
    if value in (None, ""):
        return None
    value = value.strip()
    if not ID_PATTERN.fullmatch(value):
        raise ValueError("ID must be 1-80 characters: letters, numbers, '.', '_' or '-'")
    return value


def _lane(value: str) -> str:
    value = value.strip().upper()
    if not LANE_PATTERN.fullmatch(value):
        raise ValueError("lane must look like DEL-BOM (origin and destination codes)")
    return value


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def _conflict(what: str, dependants: dict[str, int]) -> HTTPException:
    parts = [f"{count} {name}" for name, count in dependants.items() if count]
    return HTTPException(status_code=409, detail=f"{what} is still used by {', '.join(parts)}; remove or reassign them first")


_Record = TypeVar("_Record", Carrier, CarrierContract, Shipment, BillOfLading, PartnerFirm)
_RECORD_LABELS = {
    Carrier: "Carrier",
    CarrierContract: "Contract",
    Shipment: "Shipment",
    BillOfLading: "BOL",
    PartnerFirm: "Partner firm",
}


async def _tenant_record(db: AsyncSession, tenant_id: str, model: type[_Record], record_id: str) -> _Record:
    row = (await db.execute(
        select(model).where(model.tenant_id == tenant_id, model.id == record_id)
    )).scalars().first()
    if row is None:
        raise HTTPException(status_code=404, detail=f"{_RECORD_LABELS[model]} {record_id} not found")
    return row


async def _count(db: AsyncSession, model, *conditions) -> int:
    return (await db.execute(select(func.count()).select_from(model).where(*conditions))).scalar_one()


async def _id_taken(db: AsyncSession, model, tenant_id: str, record_id: str) -> bool:
    """Record IDs are unique per workspace; other workspaces may reuse them."""
    return bool(await _count(db, model, model.tenant_id == tenant_id, model.id == record_id))


# ── Carriers ─────────────────────────────────────────────────────────────────

class CarrierIn(BaseModel):
    id: str | None = None
    name: str = Field(min_length=2, max_length=200)
    carrier_code: str = Field(min_length=1, max_length=10)
    gstin: str | None = Field(default=None, max_length=20)
    bank_account: str | None = Field(default=None, max_length=50)
    status: Literal["active", "inactive"] = "active"
    onboarded_on: str | None = None

    _id = field_validator("id")(classmethod(lambda cls, v: _record_id(v)))
    _date = field_validator("onboarded_on")(classmethod(lambda cls, v: _iso(v, "onboarded_on")))

    @field_validator("carrier_code")
    @classmethod
    def _code(cls, value: str) -> str:
        value = value.strip().upper()
        if not CODE_PATTERN.fullmatch(value):
            raise ValueError("carrier_code must be 1-10 uppercase letters, numbers, '_' or '-'")
        return value


class CarrierPatch(CarrierIn):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    carrier_code: str | None = Field(default=None, min_length=1, max_length=10)
    status: Literal["active", "inactive"] | None = None


def carrier_row(c: Carrier, contract_count=0, shipment_count=0, bill_count=0, open_exceptions=0) -> dict:
    return {
        "id": c.id, "name": c.name, "carrier_code": c.carrier_code, "gstin": c.gstin,
        "bank_account": c.bank_account, "status": c.status or "active", "onboarded_on": c.onboarded_on,
        "contract_count": int(contract_count or 0), "shipment_count": int(shipment_count or 0),
        "bill_count": int(bill_count or 0), "open_exceptions": int(open_exceptions or 0),
    }


async def _carrier_with_counts(db: AsyncSession, tenant_id: str, carrier_id: str) -> dict:
    carrier = await _tenant_record(db, tenant_id, Carrier, carrier_id)
    return carrier_row(
        carrier,
        await _count(db, CarrierContract, CarrierContract.tenant_id == tenant_id, CarrierContract.carrier_id == carrier_id),
        await _count(db, Shipment, Shipment.tenant_id == tenant_id, Shipment.carrier_id == carrier_id),
        await _count(db, FreightBill, FreightBill.tenant_id == tenant_id, FreightBill.carrier_id == carrier_id),
        await _count(db, FreightBill, FreightBill.tenant_id == tenant_id, FreightBill.carrier_id == carrier_id,
                     FreightBill.status.in_(OPEN_EXCEPTION_STATUSES)),
    )


@router.get("/carriers")
async def list_carriers(
    q: str | None = Query(None, max_length=100),
    status: str | None = None,
    date_from: str | None = Query(None, description="Onboarded on or after"),
    date_to: str | None = Query(None, description="Onboarded on or before"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> dict:
    conditions = [Carrier.tenant_id == tenant_id]
    if q:
        like = f"%{q.strip()}%"
        conditions.append(or_(Carrier.name.ilike(like), Carrier.carrier_code.ilike(like), Carrier.id.ilike(like)))
    if status:
        conditions.append(Carrier.status == status)
    conditions += date_range(Carrier.onboarded_on, date_from, date_to)
    total = await _count(db, Carrier, *conditions)

    contracts = (
        select(CarrierContract.carrier_id.label("cid"), func.count().label("n"))
        .where(CarrierContract.tenant_id == tenant_id).group_by(CarrierContract.carrier_id).subquery()
    )
    shipments = (
        select(Shipment.carrier_id.label("cid"), func.count().label("n"))
        .where(Shipment.tenant_id == tenant_id).group_by(Shipment.carrier_id).subquery()
    )
    bills = (
        select(
            FreightBill.carrier_id.label("cid"),
            func.count().label("n"),
            func.sum(case((FreightBill.status.in_(OPEN_EXCEPTION_STATUSES), 1), else_=0)).label("open"),
        )
        .where(FreightBill.tenant_id == tenant_id).group_by(FreightBill.carrier_id).subquery()
    )
    rows = (await db.execute(
        select(Carrier, contracts.c.n, shipments.c.n, bills.c.n, bills.c.open)
        .outerjoin(contracts, contracts.c.cid == Carrier.id)
        .outerjoin(shipments, shipments.c.cid == Carrier.id)
        .outerjoin(bills, bills.c.cid == Carrier.id)
        .where(*conditions)
        .order_by(Carrier.name.asc())
        .limit(limit).offset(offset)
    )).all()
    return page([carrier_row(*row) for row in rows], total, limit, offset)


@router.post("/carriers", status_code=201)
async def create_carrier(
    payload: CarrierIn,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_manager),
) -> dict:
    tenant_id = user.tenant_id
    if await _count(db, Carrier, Carrier.tenant_id == tenant_id, Carrier.carrier_code == payload.carrier_code):
        raise HTTPException(status_code=409, detail=f"Carrier code {payload.carrier_code} is already in use")
    carrier_id = payload.id or f"CAR-{payload.carrier_code}"
    if await _id_taken(db, Carrier, tenant_id, carrier_id):
        if payload.id:
            raise HTTPException(status_code=409, detail=f"Carrier ID {carrier_id} already exists")
        carrier_id = _new_id("CAR")
    carrier = Carrier(id=carrier_id, tenant_id=tenant_id, **payload.model_dump(exclude={"id"}))
    db.add(carrier)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Carrier ID or code already exists") from exc
    await refresh_graph(db, tenant_id)
    return carrier_row(carrier)


@router.get("/carriers/{carrier_id}")
async def get_carrier(
    carrier_id: str,
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> dict:
    return await _carrier_with_counts(db, tenant_id, carrier_id)


@router.patch("/carriers/{carrier_id}")
async def update_carrier(
    carrier_id: str,
    payload: CarrierPatch,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_manager),
) -> dict:
    tenant_id = user.tenant_id
    carrier = await _tenant_record(db, tenant_id, Carrier, carrier_id)
    changes = payload.model_dump(exclude_unset=True, exclude={"id"})
    code = changes.get("carrier_code")
    if code and code != carrier.carrier_code and await _count(
        db, Carrier, Carrier.tenant_id == tenant_id, Carrier.carrier_code == code
    ):
        raise HTTPException(status_code=409, detail=f"Carrier code {code} is already in use")
    for field, value in changes.items():
        if value is not None or field in {"gstin", "bank_account", "onboarded_on"}:
            setattr(carrier, field, value)
    await db.commit()
    await refresh_graph(db, tenant_id)
    return await _carrier_with_counts(db, tenant_id, carrier_id)


@router.delete("/carriers/{carrier_id}", status_code=204)
async def delete_carrier(
    carrier_id: str,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_manager),
) -> Response:
    tenant_id = user.tenant_id
    carrier = await _tenant_record(db, tenant_id, Carrier, carrier_id)
    dependants = {
        "contracts": await _count(db, CarrierContract, CarrierContract.tenant_id == tenant_id, CarrierContract.carrier_id == carrier_id),
        "shipments": await _count(db, Shipment, Shipment.tenant_id == tenant_id, Shipment.carrier_id == carrier_id),
        "freight bills": await _count(db, FreightBill, FreightBill.tenant_id == tenant_id, FreightBill.carrier_id == carrier_id),
    }
    if any(dependants.values()):
        raise _conflict(f"Carrier {carrier_id}", dependants)
    await db.delete(carrier)
    await db.commit()
    await refresh_graph(db, tenant_id)
    return Response(status_code=204)


# ── Contracts ────────────────────────────────────────────────────────────────

class RateRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lane: str
    description: str | None = Field(default=None, max_length=200)
    unit: Literal["kg", "FTL"] | None = None
    rate_per_kg: float | None = Field(default=None, gt=0)
    rate_per_unit: float | None = Field(default=None, gt=0)
    unit_capacity_kg: float | None = Field(default=None, gt=0)
    alternate_rate_per_kg: float | None = Field(default=None, gt=0)
    min_charge: float | None = Field(default=None, ge=0)
    min_weight_kg: float | None = Field(default=None, ge=0)
    max_weight_kg: float | None = Field(default=None, gt=0)
    fuel_surcharge_percent: float = Field(default=0, ge=0, le=100)
    revised_on: str | None = None
    revised_fuel_surcharge_percent: float | None = Field(default=None, ge=0, le=100)
    gst_percent: float | None = Field(default=None, ge=0, le=28)

    _lane = field_validator("lane")(classmethod(lambda cls, v: _lane(v)))
    _revised = field_validator("revised_on")(classmethod(lambda cls, v: _iso(v, "revised_on")))

    @model_validator(mode="after")
    def _pricing(self) -> "RateRow":
        if self.unit == "FTL":
            if not (self.rate_per_unit and self.unit_capacity_kg):
                raise ValueError(f"{self.lane}: FTL rows need rate_per_unit and unit_capacity_kg")
        elif not self.rate_per_kg:
            raise ValueError(f"{self.lane}: per-kg rows need rate_per_kg")
        if self.max_weight_kg is not None and self.max_weight_kg < (self.min_weight_kg or 0):
            raise ValueError(f"{self.lane}: max_weight_kg must be at least min_weight_kg")
        if (self.revised_on is None) != (self.revised_fuel_surcharge_percent is None):
            raise ValueError(f"{self.lane}: give both revised_on and revised_fuel_surcharge_percent, or neither")
        return self


def _check_weight_slabs(rows: list[RateRow]) -> None:
    """A lane may repeat only as per-kg weight slabs that do not overlap."""
    lanes: dict[str, list[RateRow]] = {}
    for row in rows:
        lanes.setdefault(row.lane, []).append(row)
    for lane, slabs in lanes.items():
        if len(slabs) == 1:
            continue
        if any(row.unit == "FTL" for row in slabs):
            raise ValueError(f"{lane}: truckload lanes may appear only once in a rate card")
        slabs.sort(key=lambda row: row.min_weight_kg or 0)
        for lower, upper in zip(slabs, slabs[1:]):
            start = upper.min_weight_kg or 0
            if start == (lower.min_weight_kg or 0):
                raise ValueError(f"{lane}: repeated rows need different starting weights")
            if lower.max_weight_kg is not None and lower.max_weight_kg > start:
                raise ValueError(f"{lane}: weight slabs overlap at {start:g} kg")


class ContractIn(BaseModel):
    id: str | None = None
    carrier_id: str
    effective_date: str
    expiry_date: str
    status: Literal["active", "inactive", "expired", "suspended", "draft"] = "active"
    notes: str | None = Field(default=None, max_length=2000)
    rate_card: list[RateRow] = Field(min_length=1, max_length=200)
    extra_charges: list[AgreedCharge] | None = Field(default=None, max_length=20)
    volumetric_divisor: float | None = Field(default=None, ge=1000, le=20000, description="cm³ per kg")

    _id = field_validator("id")(classmethod(lambda cls, v: _record_id(v)))
    _eff = field_validator("effective_date")(classmethod(lambda cls, v: _iso(v, "effective_date")))
    _exp = field_validator("expiry_date")(classmethod(lambda cls, v: _iso(v, "expiry_date")))
    _extras = field_validator("extra_charges")(classmethod(lambda cls, v: one_term_per_type(v)))

    @model_validator(mode="after")
    def _window(self) -> "ContractIn":
        if self.expiry_date < self.effective_date:
            raise ValueError("expiry_date must be on or after effective_date")
        _check_weight_slabs(self.rate_card)
        return self


class ContractPatch(BaseModel):
    carrier_id: str | None = None
    effective_date: str | None = None
    expiry_date: str | None = None
    status: Literal["active", "inactive", "expired", "suspended", "draft"] | None = None
    notes: str | None = Field(default=None, max_length=2000)
    rate_card: list[RateRow] | None = Field(default=None, min_length=1, max_length=200)
    extra_charges: list[AgreedCharge] | None = Field(default=None, max_length=20)
    volumetric_divisor: float | None = Field(default=None, ge=1000, le=20000, description="cm³ per kg")

    _eff = field_validator("effective_date")(classmethod(lambda cls, v: _iso(v, "effective_date")))
    _exp = field_validator("expiry_date")(classmethod(lambda cls, v: _iso(v, "expiry_date")))
    _extras = field_validator("extra_charges")(classmethod(lambda cls, v: one_term_per_type(v)))


def contract_row(cc: CarrierContract, carrier_name: str | None) -> dict:
    today = date.today().isoformat()
    return {
        "id": cc.id, "carrier_id": cc.carrier_id, "carrier_name": carrier_name,
        "effective_date": cc.effective_date, "expiry_date": cc.expiry_date,
        "status": cc.status or "active", "notes": cc.notes, "rate_card": cc.rate_card or [],
        "extra_charges": cc.extra_charges or [], "volumetric_divisor": cc.volumetric_divisor,
        "is_active_today": (cc.status or "active") == "active" and cc.effective_date <= today <= cc.expiry_date,
    }


async def _contract_out(db: AsyncSession, cc: CarrierContract) -> dict:
    name = (await db.execute(select(Carrier.name).where(
        Carrier.tenant_id == cc.tenant_id, Carrier.id == cc.carrier_id,
    ))).scalar()
    return contract_row(cc, name)


@router.get("/contracts")
async def list_contracts(
    carrier_id: str | None = None,
    status: str | None = None,
    q: str | None = Query(None, max_length=100),
    date_from: str | None = Query(None, description="In force on or after (expiry on or after this date)"),
    date_to: str | None = Query(None, description="In force on or before (effective on or before this date)"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> dict:
    conditions = [CarrierContract.tenant_id == tenant_id]
    if carrier_id:
        conditions.append(CarrierContract.carrier_id == carrier_id)
    if status:
        conditions.append(CarrierContract.status == status)
    # Contracts in force at any time within the range.
    if start := date_param(date_from, "date_from"):
        conditions.append(CarrierContract.expiry_date >= start)
    if end := date_param(date_to, "date_to"):
        conditions.append(CarrierContract.effective_date <= end)
    if q:
        like = f"%{q.strip()}%"
        conditions.append(or_(
            CarrierContract.id.ilike(like),
            CarrierContract.notes.ilike(like),
            Carrier.name.ilike(like),
            cast(CarrierContract.rate_card, Text).ilike(like),  # lane codes
        ))
    base = select(CarrierContract, Carrier.name).join(Carrier, and_(
        Carrier.tenant_id == CarrierContract.tenant_id, Carrier.id == CarrierContract.carrier_id,
    )).where(*conditions)
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (await db.execute(
        base.order_by(Carrier.name.asc(), CarrierContract.effective_date.desc(), CarrierContract.id.asc())
        .limit(limit).offset(offset)
    )).all()
    return page([contract_row(cc, name) for cc, name in rows], total, limit, offset)


@router.post("/contracts", status_code=201)
async def create_contract(
    payload: ContractIn,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_manager),
) -> dict:
    tenant_id = user.tenant_id
    await _tenant_record(db, tenant_id, Carrier, payload.carrier_id)
    contract_id = payload.id or _new_id("CC")
    if await _id_taken(db, CarrierContract, tenant_id, contract_id):
        raise HTTPException(status_code=409, detail=f"Contract ID {contract_id} already exists")
    data = payload.model_dump(exclude={"id"})
    data["rate_card"] = [row.model_dump(exclude_none=True) for row in payload.rate_card]
    cc = CarrierContract(id=contract_id, tenant_id=tenant_id, **data)
    db.add(cc)
    await db.commit()
    await refresh_graph(db, tenant_id)
    return await _contract_out(db, cc)


@router.get("/contracts/{contract_id}")
async def get_contract(
    contract_id: str,
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> dict:
    return await _contract_out(db, await _tenant_record(db, tenant_id, CarrierContract, contract_id))


@router.patch("/contracts/{contract_id}")
async def update_contract(
    contract_id: str,
    payload: ContractPatch,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_manager),
) -> dict:
    tenant_id = user.tenant_id
    cc = await _tenant_record(db, tenant_id, CarrierContract, contract_id)
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("carrier_id"):
        await _tenant_record(db, tenant_id, Carrier, changes["carrier_id"])
    if payload.extra_charges:
        changes["extra_charges"] = [term.model_dump() for term in payload.extra_charges]
    if "rate_card" in changes and payload.rate_card is not None:
        changes["rate_card"] = [row.model_dump(exclude_none=True) for row in payload.rate_card]
        try:
            _check_weight_slabs(payload.rate_card)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    effective = changes.get("effective_date") or cc.effective_date
    expiry = changes.get("expiry_date") or cc.expiry_date
    if expiry < effective:
        raise HTTPException(status_code=422, detail="expiry_date must be on or after effective_date")
    for field, value in changes.items():
        if value is not None or field in {"notes", "extra_charges", "volumetric_divisor"}:
            setattr(cc, field, value)
    await db.commit()
    await refresh_graph(db, tenant_id)
    return await _contract_out(db, cc)


@router.delete("/contracts/{contract_id}", status_code=204)
async def delete_contract(
    contract_id: str,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_manager),
) -> Response:
    tenant_id = user.tenant_id
    cc = await _tenant_record(db, tenant_id, CarrierContract, contract_id)
    shipments = await _count(db, Shipment, Shipment.tenant_id == tenant_id, Shipment.contract_id == contract_id)
    if shipments:
        raise _conflict(f"Contract {contract_id}", {"shipments": shipments})
    await db.delete(cc)
    await db.commit()
    await refresh_graph(db, tenant_id)
    return Response(status_code=204)


# ── Shipments and BOLs ───────────────────────────────────────────────────────

class BolIn(BaseModel):
    id: str | None = None
    delivery_date: str
    actual_weight_kg: float = Field(gt=0)
    notes: str | None = Field(default=None, max_length=2000)

    _id = field_validator("id")(classmethod(lambda cls, v: _record_id(v)))
    _date = field_validator("delivery_date")(classmethod(lambda cls, v: _iso(v, "delivery_date")))


class BolPatch(BaseModel):
    delivery_date: str | None = None
    actual_weight_kg: float | None = Field(default=None, gt=0)
    notes: str | None = Field(default=None, max_length=2000)

    _date = field_validator("delivery_date")(classmethod(lambda cls, v: _iso(v, "delivery_date")))


ShipmentStatus = Literal["booked", "in_transit", "partially_delivered", "delivered", "cancelled"]


class ShipmentIn(BaseModel):
    id: str | None = None
    carrier_id: str
    contract_id: str | None = None
    lane: str
    shipment_date: str
    status: ShipmentStatus = "booked"
    total_weight_kg: float = Field(gt=0)
    volume_m3: float | None = Field(default=None, gt=0, le=10000)
    extra_services: list[Service] | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=2000)
    bols: list[BolIn] = Field(default_factory=list, max_length=100)

    _id = field_validator("id")(classmethod(lambda cls, v: _record_id(v)))
    _lane = field_validator("lane")(classmethod(lambda cls, v: _lane(v)))
    _date = field_validator("shipment_date")(classmethod(lambda cls, v: _iso(v, "shipment_date")))


class ShipmentPatch(BaseModel):
    carrier_id: str | None = None
    contract_id: str | None = None
    lane: str | None = None
    shipment_date: str | None = None
    status: ShipmentStatus | None = None
    total_weight_kg: float | None = Field(default=None, gt=0)
    volume_m3: float | None = Field(default=None, gt=0, le=10000)
    extra_services: list[Service] | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=2000)

    _lane = field_validator("lane")(classmethod(lambda cls, v: _lane(v) if v else v))
    _date = field_validator("shipment_date")(classmethod(lambda cls, v: _iso(v, "shipment_date")))


def bol_row(b: BillOfLading) -> dict:
    return {"id": b.id, "shipment_id": b.shipment_id, "delivery_date": b.delivery_date,
            "actual_weight_kg": b.actual_weight_kg, "notes": b.notes}


def shipment_row(s: Shipment, carrier_name, bol_count=0, delivered=0, billed=0, bill_count=0) -> dict:
    return {
        "id": s.id, "carrier_id": s.carrier_id, "carrier_name": carrier_name, "contract_id": s.contract_id,
        "lane": s.lane, "shipment_date": s.shipment_date, "status": s.status, "total_weight_kg": s.total_weight_kg,
        "volume_m3": s.volume_m3, "extra_services": s.extra_services or [], "notes": s.notes, "bol_count": int(bol_count or 0), "delivered_weight_kg": float(delivered or 0),
        "billed_weight_kg": float(billed or 0), "bill_count": int(bill_count or 0),
    }


def _shipment_query(tenant_id: str):
    bols = (
        select(BillOfLading.shipment_id.label("sid"), func.count().label("n"),
               func.coalesce(func.sum(BillOfLading.actual_weight_kg), 0).label("kg"))
        .where(BillOfLading.tenant_id == tenant_id).group_by(BillOfLading.shipment_id).subquery()
    )
    bills = (
        select(FreightBillLine.shipment_reference.label("sid"), func.count(FreightBill.id.distinct()).label("n"),
               func.coalesce(func.sum(case(
                   (FreightBill.status != FreightBillStatus.rejected, FreightBillLine.billed_weight_kg), else_=0,
               )), 0).label("kg"))
        .join(FreightBill, and_(FreightBill.tenant_id == FreightBillLine.tenant_id,
                                FreightBill.id == FreightBillLine.freight_bill_id))
        .where(FreightBillLine.tenant_id == tenant_id).group_by(FreightBillLine.shipment_reference).subquery()
    )
    return (
        select(Shipment, Carrier.name, bols.c.n, bols.c.kg, bills.c.kg, bills.c.n)
        .outerjoin(Carrier, and_(Carrier.tenant_id == Shipment.tenant_id, Carrier.id == Shipment.carrier_id))
        .outerjoin(bols, bols.c.sid == Shipment.id)
        .outerjoin(bills, bills.c.sid == Shipment.id)
        .where(Shipment.tenant_id == tenant_id)
    )


async def _check_shipment_refs(db: AsyncSession, tenant_id: str, carrier_id: str, contract_id: str | None) -> None:
    await _tenant_record(db, tenant_id, Carrier, carrier_id)
    if contract_id:
        cc = await _tenant_record(db, tenant_id, CarrierContract, contract_id)
        if cc.carrier_id != carrier_id:
            raise HTTPException(status_code=422, detail=f"Contract {contract_id} belongs to another carrier")


async def _shipment_detail(db: AsyncSession, tenant_id: str, shipment_id: str) -> dict:
    row = (await db.execute(_shipment_query(tenant_id).where(Shipment.id == shipment_id))).first()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Shipment {shipment_id} not found")
    data = shipment_row(*row)
    bols = (await db.execute(select(BillOfLading).where(
        BillOfLading.tenant_id == tenant_id, BillOfLading.shipment_id == shipment_id,
    ).order_by(BillOfLading.delivery_date.asc(), BillOfLading.id.asc()))).scalars().all()
    bills = (await db.execute(select(FreightBill).where(
        FreightBill.tenant_id == tenant_id, has_line(FreightBillLine.shipment_reference == shipment_id),
    ).order_by(FreightBill.created_at.asc()))).scalars().all()
    data["bols"] = [bol_row(b) for b in bols]
    here: dict[str, dict] = {}
    for line in (await db.execute(select(FreightBillLine).where(
        FreightBillLine.tenant_id == tenant_id, FreightBillLine.shipment_reference == shipment_id,
    ))).scalars():
        part = here.setdefault(line.freight_bill_id, {"lines": 0, "billed_weight_kg": 0.0, "amount_before_gst": 0.0})
        part["lines"] += 1
        part["billed_weight_kg"] += line.billed_weight_kg or 0
        part["amount_before_gst"] += round((line.base_charge or 0) + (line.fuel_surcharge or 0)
                                           + sum(extra["amount"] for extra in line.extra_charges or []), 2)
    # A bill's total covers all its lines; ``on_shipment`` is the part billed for this one.
    data["bills"] = [{**bill_summary(fb), "on_shipment": here.get(fb.id)} for fb in bills]
    return data


@router.get("/shipments")
async def list_shipments(
    carrier_id: str | None = None,
    status: str | None = None,
    q: str | None = Query(None, max_length=100),
    date_from: str | None = Query(None, description="Shipped on or after"),
    date_to: str | None = Query(None, description="Shipped on or before"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> dict:
    query = _shipment_query(tenant_id)
    conditions = []
    if carrier_id:
        conditions.append(Shipment.carrier_id == carrier_id)
    if status:
        conditions.append(Shipment.status == status)
    if q:
        like = f"%{q.strip()}%"
        conditions.append(or_(Shipment.id.ilike(like), Shipment.lane.ilike(like), Carrier.name.ilike(like),
                              Shipment.contract_id.ilike(like)))
    conditions += date_range(Shipment.shipment_date, date_from, date_to)
    if conditions:
        query = query.where(and_(*conditions))
    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = (await db.execute(
        query.order_by(Shipment.shipment_date.desc(), Shipment.id.desc()).limit(limit).offset(offset)
    )).all()
    return page([shipment_row(*row) for row in rows], total, limit, offset)


@router.post("/shipments", status_code=201)
async def create_shipment(
    payload: ShipmentIn,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict:
    tenant_id = user.tenant_id
    await _check_shipment_refs(db, tenant_id, payload.carrier_id, payload.contract_id)
    shipment_id = payload.id or _new_id("SHP")
    if await _id_taken(db, Shipment, tenant_id, shipment_id):
        raise HTTPException(status_code=409, detail=f"Shipment ID {shipment_id} already exists")
    db.add(Shipment(id=shipment_id, tenant_id=tenant_id, **payload.model_dump(exclude={"id", "bols"})))
    await db.flush()
    for index, bol in enumerate(payload.bols, start=1):
        bol_id = bol.id or f"{shipment_id}-BOL-{index}"
        if await _id_taken(db, BillOfLading, tenant_id, bol_id):
            raise HTTPException(status_code=409, detail=f"BOL ID {bol_id} already exists")
        db.add(BillOfLading(id=bol_id, tenant_id=tenant_id, shipment_id=shipment_id, **bol.model_dump(exclude={"id"})))
    await db.commit()
    await refresh_graph(db, tenant_id)
    return await _shipment_detail(db, tenant_id, shipment_id)


@router.get("/shipments/{shipment_id}")
async def get_shipment(
    shipment_id: str,
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> dict:
    return await _shipment_detail(db, tenant_id, shipment_id)


@router.patch("/shipments/{shipment_id}")
async def update_shipment(
    shipment_id: str,
    payload: ShipmentPatch,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict:
    tenant_id = user.tenant_id
    shipment = await _tenant_record(db, tenant_id, Shipment, shipment_id)
    changes = payload.model_dump(exclude_unset=True)
    carrier_id = changes.get("carrier_id") or shipment.carrier_id
    contract_id = changes["contract_id"] if "contract_id" in changes else shipment.contract_id
    await _check_shipment_refs(db, tenant_id, carrier_id, contract_id or None)
    for field, value in changes.items():
        if value is not None or field in {"contract_id", "notes", "volume_m3", "extra_services"}:
            setattr(shipment, field, (value or None) if field == "contract_id" else value)
    await db.commit()
    await refresh_graph(db, tenant_id)
    return await _shipment_detail(db, tenant_id, shipment_id)


@router.delete("/shipments/{shipment_id}", status_code=204)
async def delete_shipment(
    shipment_id: str,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_manager),
) -> Response:
    tenant_id = user.tenant_id
    shipment = await _tenant_record(db, tenant_id, Shipment, shipment_id)
    bills = await _count(db, FreightBill, FreightBill.tenant_id == tenant_id,
                         has_line(FreightBillLine.shipment_reference == shipment_id))
    if bills:
        raise _conflict(f"Shipment {shipment_id}", {"freight bills": bills})
    await db.execute(delete(BillOfLading).where(
        BillOfLading.tenant_id == tenant_id, BillOfLading.shipment_id == shipment_id,
    ))
    await db.delete(shipment)
    await db.commit()
    await refresh_graph(db, tenant_id)
    return Response(status_code=204)


@router.post("/shipments/{shipment_id}/bols", status_code=201)
async def add_bol(
    shipment_id: str,
    payload: BolIn,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict:
    tenant_id = user.tenant_id
    await _tenant_record(db, tenant_id, Shipment, shipment_id)
    bol_id = payload.id or _new_id(f"{shipment_id}-BOL")
    if await _id_taken(db, BillOfLading, tenant_id, bol_id):
        raise HTTPException(status_code=409, detail=f"BOL ID {bol_id} already exists")
    bol = BillOfLading(id=bol_id, tenant_id=tenant_id, shipment_id=shipment_id, **payload.model_dump(exclude={"id"}))
    db.add(bol)
    await db.commit()
    await refresh_graph(db, tenant_id)
    return bol_row(bol)


@router.patch("/bols/{bol_id}")
async def update_bol(
    bol_id: str,
    payload: BolPatch,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_user),
) -> dict:
    bol = await _tenant_record(db, user.tenant_id, BillOfLading, bol_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None or field == "notes":
            setattr(bol, field, value)
    await db.commit()
    await refresh_graph(db, user.tenant_id)
    return bol_row(bol)


@router.delete("/bols/{bol_id}", status_code=204)
async def delete_bol(
    bol_id: str,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_manager),
) -> Response:
    bol = await _tenant_record(db, user.tenant_id, BillOfLading, bol_id)
    await db.delete(bol)
    await db.commit()
    await refresh_graph(db, user.tenant_id)
    return Response(status_code=204)


# ── Company and partner firms ────────────────────────────────────────────────

class PartnerFirmIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    registration_number: str | None = Field(default=None, max_length=80)
    gstin: str | None = Field(default=None, max_length=20)
    contact_name: str = Field(min_length=2, max_length=120)
    contact_email: str = Field(min_length=3, max_length=200)
    contact_phone: str | None = Field(default=None, max_length=40)


class PartnerFirmPatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    registration_number: str | None = Field(default=None, max_length=80)
    gstin: str | None = Field(default=None, max_length=20)
    contact_name: str | None = Field(default=None, min_length=2, max_length=120)
    contact_email: str | None = Field(default=None, min_length=3, max_length=200)
    contact_phone: str | None = Field(default=None, max_length=40)
    status: Literal["active", "inactive"] | None = None


class CompanyIn(BaseModel):
    legal_name: str = Field(min_length=2, max_length=200)
    display_name: str = Field(min_length=2, max_length=160)
    gstin: str | None = Field(default=None, max_length=20)
    country: str = Field(default="IN", min_length=2, max_length=2)
    timezone: str = Field(default="Asia/Kolkata", max_length=60)
    billing_email: str = Field(min_length=3, max_length=200)
    ca_partner_firm_id: str | None = None
    # Omitted keeps the current policy.
    sso_required: bool | None = None


def partner_row(p: PartnerFirm) -> dict:
    return {
        "id": p.id, "name": p.name, "firm_type": p.firm_type, "registration_number": p.registration_number,
        "gstin": p.gstin, "contact_name": p.contact_name, "contact_email": p.contact_email,
        "contact_phone": p.contact_phone, "status": p.status,
    }


async def _company_out(db: AsyncSession, company: Company) -> dict:
    partner = None
    if company.ca_partner_firm_id:
        row = await db.get(PartnerFirm, company.ca_partner_firm_id)
        if row is not None and row.tenant_id == company.tenant_id:
            partner = partner_row(row)
    return {
        "id": company.id, "tenant_id": company.tenant_id, "legal_name": company.legal_name,
        "display_name": company.display_name, "gstin": company.gstin, "country": company.country,
        "timezone": company.timezone, "billing_email": company.billing_email, "status": company.status,
        "ca_partner_firm_id": company.ca_partner_firm_id, "ca_partner_firm": partner,
        "sso_required": bool(company.sso_required),
    }


async def _company(db: AsyncSession, tenant_id: str) -> Company | None:
    return (await db.execute(
        select(Company).where(Company.tenant_id == tenant_id).order_by(Company.created_at.asc())
    )).scalars().first()


@router.get("/company")
async def get_company(
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> dict | None:
    company = await _company(db, tenant_id)
    return await _company_out(db, company) if company else None


@router.put("/company")
async def upsert_company(
    payload: CompanyIn,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_workspace_owner),
) -> dict:
    tenant_id = user.tenant_id
    company = await _company(db, tenant_id)
    if company is None:
        company = Company(id=_new_id("COM"), tenant_id=tenant_id)
        db.add(company)
    data = payload.model_dump()
    sso_required = data.pop("sso_required")
    if sso_required is not None:
        if sso_required and not settings.oidc_enabled:
            raise HTTPException(status_code=422, detail="Single sign-on is not configured for this deployment")
        company.sso_required = sso_required
    if data["ca_partner_firm_id"]:
        await _tenant_record(db, tenant_id, PartnerFirm, data["ca_partner_firm_id"])
    else:
        data["ca_partner_firm_id"] = None
    for field, value in data.items():
        setattr(company, field, value)
    company.status = "active"
    await db.commit()
    return await _company_out(db, company)


@router.get("/partner-firms")
async def list_partner_firms(
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(current_tenant),
) -> list[dict]:
    rows = (await db.execute(
        select(PartnerFirm).where(PartnerFirm.tenant_id == tenant_id)
        .order_by(PartnerFirm.created_at.asc(), PartnerFirm.id.asc()).limit(limit).offset(offset)
    )).scalars().all()
    return [partner_row(p) for p in rows]


@router.post("/partner-firms")
async def upsert_partner_firm(
    payload: PartnerFirmIn,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_workspace_owner),
) -> dict:
    """Create a partner firm, or update the one with the same name."""
    tenant_id = user.tenant_id
    partner = (await db.execute(select(PartnerFirm).where(
        PartnerFirm.tenant_id == tenant_id, PartnerFirm.name == payload.name,
    ))).scalars().first()
    if partner is None:
        partner = PartnerFirm(id=_new_id("PF"), tenant_id=tenant_id, firm_type="ca_firm")
        db.add(partner)
    for field, value in payload.model_dump().items():
        setattr(partner, field, value)
    partner.status = "active"
    await db.commit()
    return partner_row(partner)


@router.patch("/partner-firms/{firm_id}")
async def update_partner_firm(
    firm_id: str,
    payload: PartnerFirmPatch,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_workspace_owner),
) -> dict:
    partner = await _tenant_record(db, user.tenant_id, PartnerFirm, firm_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None or field in {"registration_number", "gstin", "contact_phone"}:
            setattr(partner, field, value)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Another partner firm already has that name") from exc
    return partner_row(partner)


@router.delete("/partner-firms/{firm_id}", status_code=204)
async def delete_partner_firm(
    firm_id: str,
    db: AsyncSession = Depends(get_db),
    user: AuthenticatedUser = Depends(require_workspace_owner),
) -> Response:
    partner = await _tenant_record(db, user.tenant_id, PartnerFirm, firm_id)
    in_use = await _count(db, Company, Company.tenant_id == user.tenant_id, Company.ca_partner_firm_id == firm_id)
    if in_use:
        raise _conflict(f"Partner firm {firm_id}", {"company profile": in_use})
    await db.delete(partner)
    await db.commit()
    return Response(status_code=204)


# ── Bulk actions ─────────────────────────────────────────────────────────────

class BulkRecordsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[str] = Field(min_length=1, max_length=200)
    action: Literal["delete", "set_status"]
    status: str | None = Field(default=None, max_length=30)


async def _bulk_records(payload: BulkRecordsIn, db: AsyncSession, user: AuthenticatedUser, *, model,
                        statuses: tuple[str, ...], status_role: str, delete_one) -> dict:
    """Delete or change the status of many records with the single-record rules, then refresh the graph once."""
    if payload.action == "set_status":
        if payload.status not in statuses:
            raise HTTPException(status_code=422, detail=f"status must be one of {', '.join(statuses)}")
        minimum = status_role
    else:
        minimum = "manager"
    if not user.has_role(minimum):
        raise HTTPException(status_code=403, detail=f"{minimum.capitalize()} role required")
    tenant_id = user.tenant_id
    items = []
    with deferred_graph_refresh():
        for record_id in dict.fromkeys(payload.ids):
            try:
                if payload.action == "delete":
                    await delete_one(record_id, db, user)
                else:
                    record = (await db.execute(
                        select(model).where(model.tenant_id == tenant_id, model.id == record_id)
                    )).scalars().first()
                    if record is None:
                        raise HTTPException(status_code=404, detail=f"{record_id} not found")
                    record.status = payload.status
                    await db.commit()
                items.append({"id": record_id, "ok": True})
            except HTTPException as exc:
                await db.rollback()
                items.append({"id": record_id, "ok": False, "error": str(exc.detail)})
    if any(item["ok"] for item in items):
        await refresh_graph(db, tenant_id)
    succeeded = sum(item["ok"] for item in items)
    return {"action": payload.action, "succeeded": succeeded, "failed": len(items) - succeeded, "items": items}


@router.post("/carriers/bulk", tags=["Bulk actions"])
async def bulk_carriers(payload: BulkRecordsIn, db: AsyncSession = Depends(get_db),
                        user: AuthenticatedUser = Depends(require_user)) -> dict:
    return await _bulk_records(payload, db, user, model=Carrier, statuses=("active", "inactive"),
                               status_role="manager", delete_one=delete_carrier)


@router.post("/contracts/bulk", tags=["Bulk actions"])
async def bulk_contracts(payload: BulkRecordsIn, db: AsyncSession = Depends(get_db),
                         user: AuthenticatedUser = Depends(require_user)) -> dict:
    return await _bulk_records(payload, db, user, model=CarrierContract,
                               statuses=("active", "inactive", "expired", "suspended", "draft"),
                               status_role="manager", delete_one=delete_contract)


@router.post("/shipments/bulk", tags=["Bulk actions"])
async def bulk_shipments(payload: BulkRecordsIn, db: AsyncSession = Depends(get_db),
                         user: AuthenticatedUser = Depends(require_user)) -> dict:
    return await _bulk_records(payload, db, user, model=Shipment,
                               statuses=("booked", "in_transit", "partially_delivered", "delivered", "cancelled"),
                               status_role="user", delete_one=delete_shipment)
