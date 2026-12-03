import json
from pathlib import Path

import pytest

from trading_intel.jaguar.trades import clean_trade

_BASE = {"trade_date": "2026-12-02", "symbol": "amzn", "structure": "CALL 270 2026-12-04", "kind": "call"}


def test_clean_defaults_and_uppercase():
    t = clean_trade(_BASE)
    assert t["symbol"] == "AMZN" and t["source_kind"] == "live" and t["status"] == "open" and t["entry_price_source"] == "na"


@pytest.mark.parametrize("bad", [{"kind": "x"}, {"entry_price": 1.0}, {"status": "weird"}, {"source_kind": "x"}, {"entry_price_source": "guess"}])
def test_rejects_bad(bad):
    with pytest.raises(ValueError):
        clean_trade({**_BASE, **bad})


def test_seed_file_valid():
    p = Path("research/email_read/jaguar_trades/20261203_seed.json")
    if p.exists():
        for r in json.loads(p.read_text(encoding="utf-8")):
            clean_trade(r)
