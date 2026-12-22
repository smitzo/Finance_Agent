"""Shared comparisons for duplicate candidates. Each workflow chooses eligible rows."""

from sqlalchemy import func

from app.models.db_models import FreightBill


def normalized_bill_number_column():
    return func.regexp_replace(func.upper(FreightBill.bill_number), "[^A-Z0-9]", "", "g")


def normalized_carrier_name(name: str | None) -> str:
    return (name or "").strip().lower()


def same_carrier(
    carrier_id: str | None,
    carrier_name: str | None,
    other_id: str | None,
    other_name: str | None,
) -> bool:
    """Two known IDs take precedence. Otherwise require a nonempty matching name."""
    if carrier_id and other_id:
        return carrier_id == other_id
    name = normalized_carrier_name(carrier_name)
    return bool(name) and name == normalized_carrier_name(other_name)
