"""Bad-expiry guard for iv_tenor_snapshots (2026-12-02: 12/01 SPX 1M ATM banked 51.7%)."""
import numpy as np

from trading_intel.scheduler.jobs.iv_tenor_snapshots import clean_term_mask, cm_interp


def test_spike_expiry_dropped_and_interp_sane():
    dte = np.array([1, 3, 8, 15, 22, 29, 36, 50, 64, 92], dtype=float)
    atm = np.array([0.18, 0.17, 0.17, 0.17, 0.17, 0.95, 0.175, 0.178, 0.18, 0.185])
    keep = clean_term_mask(dte, atm)
    assert not keep[5] and keep.sum() == 9
    iv = cm_interp(dte[keep], atm[keep], 30)
    assert 0.16 < iv < 0.19
    assert cm_interp(dte, atm, 30) > 0.5  # what the job banked before the guard


def test_clean_curve_untouched_and_out_of_range_dropped():
    dte = np.array([2, 9, 16, 30, 45, 90], dtype=float)
    atm = np.array([0.14, 0.15, 0.155, 0.16, 0.165, 0.17])
    assert clean_term_mask(dte, atm).all()
    atm2 = atm.copy()
    atm2[0] = 0.0
    assert not clean_term_mask(dte, atm2)[0]
