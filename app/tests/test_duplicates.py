"""Which bills count as coming from the same carrier for duplicate detection."""

from app.services.duplicates import CarrierIdentity


def test_names_match_once_formatting_and_legal_words_are_ignored() -> None:
    first = CarrierIdentity.of(None, "M/s Demo Atlas Freight")
    assert first.same_as(CarrierIdentity.of(None, "Demo Atlas Freight Pvt Ltd"))
    assert first.same_as(CarrierIdentity.of(None, "DEMO ATLAS FREIGHT."))
    assert not first.same_as(CarrierIdentity.of(None, "Demo Atlas Logistics"))


def test_known_ids_decide_when_both_bills_have_one() -> None:
    a = CarrierIdentity.of("CAR-A", "Atlas Freight")
    assert a.same_as(CarrierIdentity.of("CAR-A", "Something Else"))
    assert not a.same_as(CarrierIdentity.of("CAR-B", "Atlas Freight"))


def test_a_bill_without_id_matches_the_carriers_name_on_record() -> None:
    filed_by_id = CarrierIdentity.of("CAR-A", None, "Atlas Freight Pvt Ltd")
    assert filed_by_id.same_as(CarrierIdentity.of(None, "M/s Atlas Freight"))
    assert CarrierIdentity.of(None, "M/s Atlas Freight").same_as(filed_by_id)


def test_blank_names_never_match() -> None:
    assert not CarrierIdentity.of(None, "").same_as(CarrierIdentity.of(None, None))
    assert not CarrierIdentity.of(None, "Pvt Ltd").same_as(CarrierIdentity.of(None, "M/s"))
