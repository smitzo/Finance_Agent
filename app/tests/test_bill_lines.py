from app.services.bill_lines import header_totals


def line(**fields) -> dict:
    return {"shipment_reference": "SHP-1", "lane": "DEL-BOM", "billed_weight_kg": 100, "rate_per_kg": 12,
            "billing_unit": "kg", "base_charge": 1200, "fuel_surcharge": 96.1, "extra_charges": None, **fields}


def test_the_bill_keeps_the_totals_of_its_lines():
    pickup = [{"type": "pickup", "amount": 150}]
    totals = header_totals([line(extra_charges=pickup), line(shipment_reference="SHP-2", extra_charges=pickup)])
    assert (totals["base_charge"], totals["fuel_surcharge"], totals["billed_weight_kg"]) == (2400, 192.2, 200)
    assert totals["extra_charges"] == [{"type": "pickup", "amount": 300}]
    assert (totals["lane"], totals["shipment_reference"], totals["line_count"]) == ("DEL-BOM", None, 2)


def test_different_units_are_not_added_up_as_one():
    totals = header_totals([line(), line(billing_unit="FTL", rate_per_kg=None)])
    assert (totals["billing_unit"], totals["rate_per_kg"]) == ("mixed", None)
