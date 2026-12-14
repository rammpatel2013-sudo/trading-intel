"""mf_width (2026-12-14): model-free 0DTE width and the nightly z-score."""
import math
from pathlib import Path

from trading_intel.vol.mf_width import model_free_sigma, run, score_minutes, straddle_sigma


def _bs_strip(S=7000.0, sig=0.007):
    # Bachelier-ish synthetic 0DTE strip: prices from a normal with sd S*sig
    sd = S * sig
    ks = [S - 100 + 5 * i for i in range(41)]
    def n_pdf(x): return math.exp(-x * x / 2) / math.sqrt(2 * math.pi)
    def n_cdf(x): return 0.5 * (1 + math.erf(x / math.sqrt(2)))
    cm, pm = [], []
    for k in ks:
        d = (S - k) / sd
        c = (S - k) * n_cdf(d) + sd * n_pdf(d)
        cm.append(c); pm.append(c - (S - k))
    return ks, cm, pm, S


def test_model_free_matches_true_width() -> None:
    ks, cm, pm, S = _bs_strip()
    mf = model_free_sigma(ks, cm, pm)
    st = straddle_sigma(ks, cm, pm, S)
    assert mf is not None and abs(mf - 0.007) < 0.0007
    assert st is not None and abs(st - 0.007) < 0.0003


def test_thin_strip_is_none() -> None:
    assert model_free_sigma([7000, 7005], [3, 1], [1, 3]) is None


def test_score_and_run(tmp_path: Path) -> None:
    ks, cm, pm, S = _bs_strip()
    rows = [{"t": t, "x": S, "k": ks, "cm": cm, "pm": pm, "s": "SPX"} for t in ("10:00", "12:00", "15:59")]
    sc = score_minutes(rows, S + S * 0.007)
    assert len(sc) == 6 and abs(sc[0]["z_strad"] - 1.0) < 0.06
    import json
    (tmp_path / "flow_20261214.ndjson").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    obj = run(tmp_path)
    assert "2026-12-14" in obj["days"] and obj["summary"]["straddle"]["n"] == 6
