"""
اختبارات ما قبل 1-هـ كُتبت للقواعد السابقة، فتعمل بـ grid_firewall_enabled=False.
اختبارات 1-هـ (test_phase1e_grid_firewall.py) تشغّل الوضع الجديد بنفسها.
"""
import os
import sys

import pytest

_BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)


@pytest.fixture(autouse=True)
def _previous_trade_rules(monkeypatch):
    from config import STRATEGY
    monkeypatch.setitem(STRATEGY, "grid_firewall_enabled", False)
