"""Extra charges on bills and contracts, shared by the bill and record routes."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Service = Literal["pickup", "delivery", "loading", "unloading", "docket", "detention", "toll", "insurance"]


class ExtraCharge(BaseModel):
    """One extra line on a bill, before GST. ``other`` can never have been agreed."""
    model_config = ConfigDict(extra="forbid")

    type: Service | Literal["other"]
    amount: float = Field(gt=0, allow_inf_nan=False)


class AgreedCharge(BaseModel):
    """The most a carrier may charge per shipment for one extra."""
    model_config = ConfigDict(extra="forbid")

    type: Service
    amount: float = Field(gt=0, allow_inf_nan=False)
    # Otherwise it is payable only when the shipment records the service.
    always: bool = False


def one_term_per_type(terms: list[AgreedCharge] | None) -> list[AgreedCharge] | None:
    types = [term.type for term in terms or []]
    if len(types) != len(set(types)):
        raise ValueError("list each extra charge once per contract")
    return terms
