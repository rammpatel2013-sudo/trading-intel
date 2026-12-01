"""Phase 5 B1 — beta-reset states (pure)."""

from datetime import date, timedelta

from trading_intel.market import beta_reset as br


def _mk(n, f):
    d0 = date(2024, 1, 1)
    return {d0 + timedelta(days=i): f(i) for i in range(n)}


def test_quiet_market_is_intact():
    spx = _mk(400, lambda i: 4000 * (1 + 0.0004) ** i * (1 + 0.004 * ((-1) ** i)))
    splv = _mk(400, lambda i: 60 * (1 + 0.0002) ** i * (1 + 0.001 * ((-1) ** i)))
    sphb = _mk(400, lambda i: 80 * (1 + 0.0006) ** i * (1 + 0.007 * ((-1) ** i)))
    rows = br.compute(spx, splv, sphb)
    assert rows[-1].low_beta_state == "intact"
    assert rows[-1].beta_frozen is not None
    assert "Low beta" in br.plain_read(rows[-1])


def test_washout_breaks_low_beta_and_high_beta_holds():
    n, k = 395, 380

    def spx_f(i):
        base = 4000 * (1 + 0.0004) ** min(i, k) * (1 + 0.004 * ((-1) ** i))
        return base * (0.985 ** (i - k)) if i > k else base

    def splv_f(i):  # low beta outperforms into k (ratio highs), then falls WITH the market
        base = 60 * (1 + 0.0007) ** min(i, k) * (1 + 0.001 * ((-1) ** i))
        return base * (0.982 ** (i - k)) if i > k else base

    def sphb_f(i):  # high beta beta~1.75 pre-shock, then holds (falls far less than beta implies)
        base = 80 * (1 + 0.0007) ** min(i, k) * (1 + 0.007 * ((-1) ** i))
        return base * (0.99 ** (i - k)) if i > k else base

    cor = {"COR3M": _mk(n, lambda i: 12.0 if i <= k else 12.0 + 2.0 * (i - k))}
    rows = br.compute(_mk(n, spx_f), _mk(n, splv_f), _mk(n, sphb_f), cor)
    last = rows[-1]
    assert last.abs_break and last.rel_break and last.corr_break
    assert last.low_beta_state == "broken"
    assert last.high_beta_state == "holding"
    assert last.label == "RESET"


# ---------------------------------------------------------------- credit leg (2026-12-01)
def _flat(n, v):
    return _mk(n, lambda i: v)


def test_credit_states_calm_panic_and_turning():
    n = 60
    iei = _flat(n, 100.0)
    hyg = _mk(n, lambda i: 70.0 if i < 40 else 70.0 * (1 - 0.003 * (i - 39)))  # ~-6% over the last 20
    c = br._credit(hyg, iei)
    days = sorted(c)
    assert c[days[30]][3] == "calm"
    last = c[days[-1]]
    assert last[3] == "panic" and last[2] <= br.CREDIT_PANIC and last[4] is False
    hyg2 = dict(hyg)
    hyg2[days[-1]] = 70.0 * 0.985  # bounces back above its 5-day average
    assert br._credit(hyg2, iei)[days[-1]][4] is True


def test_verdict_combines_label_and_credit():
    assert br.verdict("RESET", None, None) == "RESET"
    assert br.verdict("RESET", "calm", True) == "RESET · credit confirms"
    assert br.verdict("reset forming", "panic", True) == "reset forming · credit turning up"
    assert br.verdict("RESET", "nervous", False).endswith("wait")
    assert br.verdict("low beta breaking, high beta not holding", "panic", False).startswith("risk-off")
    assert br.verdict("no reset", "nervous", False) == "no reset"


def test_compute_fills_credit_and_simple_read():
    spx = _mk(120, lambda i: 4000 * (1 + 0.0004) ** i * (1 + 0.004 * ((-1) ** i)))
    splv = _mk(120, lambda i: 60 * (1 + 0.0002) ** i)
    sphb = _mk(120, lambda i: 80 * (1 + 0.0006) ** i * (1 + 0.007 * ((-1) ** i)))
    rows = br.compute(spx, splv, sphb, None, _flat(120, 80.0), _flat(120, 100.0))
    last = rows[-1]
    assert last.credit_state == "calm" and last.hyg_iei == 0.8 and last.verdict == last.label
    sr = br.simple_read(last)
    assert len(sr["answers"]) == 3 and sr["headline"] and sr["score"].endswith("/3")
    assert "Credit (HYG/IEI)" in br.plain_read(last)
    # no credit data -> two answers, credit columns empty, old behaviour kept
    plain = br.compute(spx, splv, sphb)[-1]
    assert plain.credit_state is None and plain.verdict == plain.label
    assert len(br.simple_read(plain)["answers"]) == 2
