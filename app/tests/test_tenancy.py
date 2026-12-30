from __future__ import annotations

import pytest

from app.services.demo_data_service import build_demo_dataset
from app.tenancy import normalize_tenant_id


def test_normalize_tenant_id_defaults_and_validates() -> None:
    assert normalize_tenant_id(None) == "default"
    assert normalize_tenant_id("acme_ops-1") == "acme_ops-1"

    with pytest.raises(ValueError):
        normalize_tenant_id("../bad")


def test_demo_dataset_assigns_every_record_to_tenant() -> None:
    tenant_id = "tenant_a"
    data = build_demo_dataset(tenant_id)

    for rows in data.values():
        assert rows
        assert {row["tenant_id"] for row in rows} == {tenant_id}
