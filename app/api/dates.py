"""Date validation shared by bill and master data routes."""

from fastapi import HTTPException

from app.agent.rules import parse_bill_date


def iso_date(value: object, error: str) -> str:
    parsed = parse_bill_date(value)
    if parsed is None:
        raise ValueError(error)
    return parsed.isoformat()


def bill_date(value: object) -> str:
    return iso_date(value, "bill_date must be YYYY-MM-DD, DD/MM/YYYY or DD-MM-YYYY")


def date_param(value: str | None, name: str | None = None) -> str | None:
    if not value:
        return None
    error = f"{name} must be a date (YYYY-MM-DD)" if name else f"Invalid date '{value}'"
    try:
        return iso_date(value, error)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def date_range(column, date_from: str | None, date_to: str | None, *, named: bool = True) -> list:
    """Inclusive range for an ISO date column. Bill errors quote the value instead of the parameter."""
    conditions = []
    if start := date_param(date_from, "date_from" if named else None):
        conditions.append(column >= start)
    if end := date_param(date_to, "date_to" if named else None):
        conditions.append(column <= end)
    return conditions
