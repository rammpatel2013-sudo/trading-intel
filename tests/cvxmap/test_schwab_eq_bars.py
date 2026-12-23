"""Schwab stock 1-minute bars on the ES socket (2026-12-13): parsed with volume; a refusal never stops ES / NQ."""
import json

from trading_intel.clients import schwab_stream as ss


def test_chart_equity_parsed_with_volume():
    raw = json.dumps({"data": [{"service": "CHART_EQUITY", "content": [
        {"key": "SPY", "1": 150, "2": 700.1, "3": 700.5, "4": 699.9, "5": 700.2, "6": 123456, "7": 1797258600000, "8": 20436}]}]})
    ev = ss.parse_message(raw)
    assert ev[0]["kind"] == "eqbar"
    r = ev[0]["row"]
    assert r["symbol"] == "SPY" and r["close"] == 700.2 and r["volume"] == 123456 and r["source"] == "schwab"
    assert (r["open"], r["high"], r["low"]) == (700.1, 700.5, 699.9)      # field 1 is a counter, not the open (12/22: 150.0)


def test_subs_include_equity_only_when_asked():
    si = {"schwabClientCustomerId": "c", "schwabClientCorrelId": "x"}
    assert len(ss.subs_msgs(si, ["/ES"])) == 2
    m = ss.subs_msgs(si, ["/ES"], ["SPY", "QQQ"])
    assert len(m) == 3 and "CHART_EQUITY" in m[2] and "SPY,QQQ" in m[2]


def test_dollar_index_symbol():
    assert ss.our_symbol("$SPX") == "SPX" and ss.our_symbol("/ESZ26") == "ESZ26"
