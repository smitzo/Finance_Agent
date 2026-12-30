"""Every bill in seed_data.json gets the result the file says it should.

Run with DATABASE_URL and TEST_DATABASE_URL pointing at the same disposable,
migrated database:  pytest -m integration
"""

from __future__ import annotations

import json
import os

import pytest

from app.tests.integration.test_long_bills_postgres import ws  # noqa: F401 - a signed-in workspace
from scripts.seed_loader import SEED_FILE, load_seed

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not configured"),
]


@pytest.mark.asyncio
async def test_sample_bills_get_their_expected_result(ws, capsys):  # noqa: F811
    await load_seed(tenant_id=ws.tenant)
    await load_seed(tenant_id=ws.tenant)  # a second run adds nothing
    assert capsys.readouterr().out.count(": added\n") == 8

    bills = json.loads(SEED_FILE.read_text(encoding="utf-8"))["freight_bills"]
    found = {}
    for bill in bills:
        audited = await ws.audit(bill["id"])
        found[bill["id"]] = (audited["status"], audited["payable_amount"], [f["code"] for f in audited["issues"]])
    assert {key: value[:2] for key, value in found.items()} == {
        bill["id"]: (bill["expected"]["status"], bill["expected"]["payable"]) for bill in bills
    }, found

    september = await ws.call("GET", "/freight-bills/SB-01")
    assert [line["outcome"] for line in september["lines"]] == ["pay", "pay", "pay_agreed", "pay", "pay"]
