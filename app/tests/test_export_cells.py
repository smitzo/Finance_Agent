"""CSV cell formatting of streamed bill exports."""

from datetime import datetime

from app.services.bill_export import _cell


def test_cells_match_the_browser_export_format() -> None:
    assert _cell(None) == ""
    assert _cell(1200.0) == 1200 and _cell(1274.4) == 1274.4 and _cell(0.0) == 0
    assert _cell(datetime(2026, 12, 1, 10, 0, 5)) == "2026-12-01T10:00:05"
    assert _cell("Konkan Roadways") == "Konkan Roadways"


def test_text_a_spreadsheet_would_run_is_neutralized() -> None:
    for text in ("=SUM(A1)", "+1", "-1", "@cmd", " =x", "\tx"):
        assert _cell(text) == f"'{text}"
