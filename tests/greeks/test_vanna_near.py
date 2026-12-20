"""vanna_near (2026-12-19): near-dated vanna per name per session - hand-worked one-contract case, the 1-8 day window,
the own-history z and the plain labels (descriptor: claude/nve-near-test-20261219.md)."""
from __future__ import annotations

import math
from datetime import date, datetime, time

from trading_intel.greeks import defs as D
from trading_intel.greeks import vanna_near as VN

DAY = date(2026, 12, 17)   # Thursday


def _leg(dd, k=100.0, cp="C", oi=1000.0, iv=0.30):
    return {"expiry": date.fromordinal(DAY.toordinal() + dd), "strike": k, "cp": cp, "oi": oi, "iv": iv}


def test_one_contract_matches_hand_formula():
    r = VN.near_read([_leg(1)], 100.0, DAY)
    T = D.years_to_settlement(date(2026, 12, 18), datetime.combine(DAY, time(16, 0)), "PM")
    sq = 0.30 * math.sqrt(T)
    d1 = 0.5 * sq                                 # S = K, F = S, r = 0
    vanna = -math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi) * (d1 - sq) / 0.30
    want = 1000 * vanna * 100 * 100.0 * 0.01 / 1e9   # D5: sign * OI * vanna * mult * S * 0.01 / 1e9
    assert math.isclose(r["vn_near"], want, rel_tol=1e-9)
    assert math.isclose(r["vn_near_oi"], want * 1e9 / 1000, rel_tol=1e-9)
    assert r["near_oi"] == 1000


def test_window_and_sign():
    base = VN.near_read([_leg(1)], 100.0, DAY)["vn_near"]
    assert VN.near_read([_leg(0), _leg(9)], 100.0, DAY) is None            # expired today / too far -> nothing near
    put = VN.near_read([_leg(1, cp="P")], 100.0, DAY)["vn_near"]
    assert math.isclose(put, -base)                                        # naive sign: puts -
    assert VN.near_read([_leg(1, oi=100)], 100.0, DAY) is None             # under the 500-contract floor
    assert VN.near_read([_leg(1, iv=None)], 100.0, DAY) is None            # no IV -> no greek (D3)


def test_own_z_room_label():
    h = [1.0, 2.0, 3.0, 2.0, 1.0, 2.0, 3.0, 2.0]
    z = VN.own_z(h, -1.0)
    assert z is not None and z < VN.ROOM_Z and VN.room(z) is True
    assert VN.own_z(h[:5], 0.0) is None                                    # needs 8 earlier readings
    assert VN.own_z([2.0] * 10, 1.0) is None                               # flat history
    assert VN.label(None).startswith("not enough")
    assert VN.label(-2) == "room to move, either way" and VN.label(2) == "more held than usual" and VN.label(0) == "normal"
