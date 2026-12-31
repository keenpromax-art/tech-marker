"""Runs the real Streamlit scripts headlessly (demo data) for every timeframe."""
import sys
from pathlib import Path
import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from config import TIMEFRAMES  # noqa: E402


def _demo_toggle(at):
    return next(t for t in at.toggle if t.label.startswith("Demo data"))


@pytest.mark.parametrize("tf", list(TIMEFRAMES))
def test_main_page_every_timeframe(tf):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.session_state["tf"] = tf
    at.run()
    _demo_toggle(at).set_value(True).run()
    assert not at.exception, at.exception
    assert any(m.label == "Price" for m in at.metric)


def test_scanner_page_demo():
    at = AppTest.from_file(str(ROOT / "pages" / "1_Scanner.py"), default_timeout=120)
    at.run()
    _demo_toggle(at).set_value(True).run()
    at.button[0].click().run()
    assert not at.exception, at.exception
    assert at.session_state["scan"] is not None and len(at.session_state["scan"]) > 0


def test_heatmap_page_demo():
    at = AppTest.from_file(str(ROOT / "pages" / "3_Heatmap.py"), default_timeout=180)
    at.run()
    _demo_toggle(at).set_value(True).run()
    at.button[0].click().run()
    assert not at.exception, at.exception
    assert len(at.session_state["heat"]) > 0


def test_backtest_page_demo():
    at = AppTest.from_file(str(ROOT / "pages" / "2_Backtest.py"), default_timeout=300)
    at.run()
    _demo_toggle(at).set_value(True).run()
    at.text_area[0].set_value("AAA\nBBB").run()
    at.button[0].click().run()
    assert not at.exception, at.exception
    assert not at.session_state["bt"]["errors"] and len(at.session_state["bt"]["trades"]) > 0
    next(t for t in at.toggle if t.label.startswith("Include weak")).set_value(True).run()
    assert not at.exception, at.exception
    assert any(m.label == "Reached target" for m in at.metric)
