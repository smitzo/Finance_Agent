"""Load sample transporters, contracts, trips and bills into a workspace.

    python scripts/seed_loader.py [seed_data.json] [workspace]

Without a workspace it uses DEFAULT_TENANT_ID; the demo sign-in opens `demo`.

Safe to run again: records that already exist are left as they are. The bills
are stored as pending; re-audit them from the app to see each result.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

# Make sure app is importable from project root
sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.rules import carrier_name_key
from app.db.session import AsyncSessionLocal
from app.models.db_models import (
    LINE_INPUT_FIELDS,
    AuditLog,
    BillOfLading,
    Carrier,
    CarrierContract,
    FreightBill,
    FreightBillStatus,
    Shipment,
)
from app.services.bill_lines import header_totals
from app.tenancy import normalize_tenant_id

PROJECT_ROOT = Path(__file__).parent.parent
SEED_FILE = PROJECT_ROOT / "seed_data.json"

# In the order their references need.
RECORDS = (
    ("carriers", Carrier),
    ("carrier_contracts", CarrierContract),
    ("shipments", Shipment),
    ("bills_of_lading", BillOfLading),
)


def main() -> None:
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    path, workspace = (*sys.argv[1:3], None, None)[:2]
    asyncio.run(load_seed(resolve_seed_path(path), tenant_id=workspace))


def resolve_seed_path(arg_path: str | None = None) -> Path:
    path = PROJECT_ROOT / arg_path if arg_path else SEED_FILE  # an absolute argument stays as it is
    if not path.exists():
        raise FileNotFoundError(f"No seed file at {path}")
    return path


async def _exists(db: AsyncSession, model, tenant_id: str, pk: str) -> bool:
    return (await db.execute(select(model.id).where(model.tenant_id == tenant_id, model.id == pk))).first() is not None


async def _same_bill_number(db: AsyncSession, tenant_id: str, record: dict) -> str | None:
    """The stored bill with this number from the same carrier, by its ID or its name."""
    stored = await db.execute(select(FreightBill.id, FreightBill.carrier_id, FreightBill.carrier_name).where(
        FreightBill.tenant_id == tenant_id, FreightBill.bill_number == record["bill_number"]))
    for bill_id, carrier_id, carrier_name in stored:
        if (carrier_id and carrier_id == record.get("carrier_id")) or carrier_name_key(carrier_name) == carrier_name_key(record["carrier_name"]):
            return bill_id
    return None


async def load_seed(seed_path: Path | None = None, tenant_id: str | None = None) -> None:
    seed_path = seed_path or resolve_seed_path()
    tenant_id = normalize_tenant_id(tenant_id)
    print(f"Loading {seed_path} into workspace {tenant_id}")
    data = json.loads(seed_path.read_text(encoding="utf-8"))

    async with AsyncSessionLocal() as db:
        for key, model in RECORDS:
            added = 0
            for record in data.get(key, []):
                if not await _exists(db, model, tenant_id, record["id"]):
                    db.add(model(tenant_id=tenant_id, **record))
                    added += 1
            await db.flush()
            print(f"  {key}: {added} added, {len(data.get(key, [])) - added} already there")

        for record in data.get("freight_bills", []):
            if await _exists(db, FreightBill, tenant_id, record["id"]):
                print(f"  bill {record['id']}: already there")
                continue
            if duplicate := await _same_bill_number(db, tenant_id, record):
                print(f"  bill {record['id']}: skipped, {duplicate} has the same number and carrier")
                continue
            db.add(FreightBill(
                tenant_id=tenant_id,
                status=FreightBillStatus.pending,
                evidence={"seed_scenario": record["scenario"]} if record.get("scenario") else None,
                **_columns(record),
            ))
            # The log entry needs the stored bill, and the next bill's lookup must see it; autoflush is off.
            await db.flush()
            db.add(AuditLog(tenant_id=tenant_id, freight_bill_id=record["id"], event="seed_bill_loaded", detail={"source": "seed_loader"}))
            print(f"  bill {record['id']}: added")
        await db.commit()
    print("Sample data loaded.")


def _columns(record: dict) -> dict:
    """The bill's columns and its lines, as on intake: a bill without ``lines`` is one line itself."""
    lines = record.get("lines") or [{field: record.get(field) for field in LINE_INPUT_FIELDS}]
    own = {key: value for key, value in record.items() if key not in {"scenario", "expected", *LINE_INPUT_FIELDS}}
    return {**own, **header_totals(lines), "lines": lines}


if __name__ == "__main__":
    main()
