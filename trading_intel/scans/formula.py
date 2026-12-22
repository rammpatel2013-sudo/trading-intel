"""TC2000-style formulas over all stocks at once (2026-12-22).

    compile_formula("c/c1>=1.04 and v>v1 and v>=100000").run(bars, fields) -> bool per stock (today)

What it reads (upper / lower case both fine; V is in SHARES, TC2000's old posts used hundreds):
  C O H L V            today; C1 = yesterday, V5 = five days ago
  AVGC50  AVGC50.3     simple average (3 days ago) of C O H L V;  XAVGC21 = exponential average
  MAXH250 MINL20.1     highest / lowest over n days (.1 = as of yesterday)
  ATR14  RSI14  ADR20  Wilder ATR and RSI; ADR = average daily range in % (high / low - 1)
  STOC10.4  STOC10.4.4 stochastic %K 10 smoothed 4; its 4-day average
  AVG(x,n) SUM(x,n) MAX(x,n) MIN(x,n) COUNTTRUE(x,n) REF(x,n) XUP(a,b) XDOWN(a,b) ABS(x) SQR(x) LOG(x) IIF(c,a,b)
  + - * /  > >= < <= = <>  AND OR NOT ( )
  any name in ``fields`` (CAP, FLOAT, SHORT, SALESG, EPSG, GL, ATH, RWB, RS, THRUST, ...): one number per stock
Missing data (new listing, unknown float) makes a comparison False, never an error.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import numpy as np

_TOK = re.compile(r"\s*(?:(\d+\.?\d*|\.\d+)|([A-Za-z][A-Za-z_]*\d*(?:\.\d+)*)|(>=|<=|<>|[-+*/()<>=,]))")
_BAR = re.compile(r"^([COHLV])(\d*)$")
_ROLL = re.compile(r"^(AVG|XAVG|MAX|MIN)([COHLV])(\d+)(?:\.(\d+))?$")
_IND = re.compile(r"^(ATR|RSI|ADR)(\d+)(?:\.(\d+))?$")
_STOC = re.compile(r"^STOC(\d+)\.(\d+)(?:\.(\d+))?$")
FUNCS = {"AVG": 2, "SUM": 2, "MAX": 2, "MIN": 2, "COUNTTRUE": 2, "REF": 2, "XUP": 2, "XDOWN": 2, "ABS": 1, "SQR": 1,
         "LOG": 1, "IIF": 3}
WINDOWED = {"AVG", "SUM", "MAX", "MIN", "COUNTTRUE", "REF"}
MAX_N = 260


class FormulaError(ValueError):
    """The formula can't be read; the message is written for the person who typed it."""


def tokens(text: str) -> list[tuple[str, Any]]:
    out, i, text = [], 0, text.rstrip()
    while i < len(text):
        m = _TOK.match(text, i)
        if not m:
            raise FormulaError(f"can't read '{text[i:].strip()[:12]}'")
        num, name, op = m.groups()
        if num is not None:
            out.append(("num", float(num)))
        elif name is not None:
            out.append(("name", name.upper()))
        else:
            out.append(("op", op))
        i = m.end()
    return out


class _Parser:
    def __init__(self, text: str) -> None:
        self.t, self.i = tokens(text), 0

    def peek(self) -> tuple[str, Any]:
        return self.t[self.i] if self.i < len(self.t) else ("end", None)

    def take(self, kind: str, val: Any = None) -> bool:  # noqa: ANN401
        k, v = self.peek()
        if k == kind and (val is None or v == val):
            self.i += 1
            return True
        return False

    def need(self, val: str) -> None:
        if not self.take("op", val):
            raise FormulaError(f"missing '{val}'")

    def parse(self) -> tuple:
        if not self.t:
            raise FormulaError("the formula is empty")
        e = self.or_()
        if self.peek()[0] != "end":
            raise FormulaError(f"unexpected '{self.peek()[1]}'")
        return e

    def or_(self) -> tuple:
        e = self.and_()
        while self.take("name", "OR"):
            e = ("OR", e, self.and_())
        return e

    def and_(self) -> tuple:
        e = self.not_()
        while self.take("name", "AND"):
            e = ("AND", e, self.not_())
        return e

    def not_(self) -> tuple:
        return ("NOT", self.not_()) if self.take("name", "NOT") else self.cmp()

    def cmp(self) -> tuple:
        e = self.sum_()
        k, v = self.peek()
        if k == "op" and v in (">", ">=", "<", "<=", "=", "<>"):
            self.i += 1
            e = (v, e, self.sum_())
        return e

    def sum_(self) -> tuple:
        e = self.prod()
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.peek()[1]
            self.i += 1
            e = (op, e, self.prod())
        return e

    def prod(self) -> tuple:
        e = self.unary()
        while self.peek() in (("op", "*"), ("op", "/")):
            op = self.peek()[1]
            self.i += 1
            e = (op, e, self.unary())
        return e

    def unary(self) -> tuple:
        if self.take("op", "-"):
            return ("-", ("num", 0.0), self.unary())
        if self.take("op", "("):
            e = self.or_()
            self.need(")")
            return e
        k, v = self.peek()
        if k == "num":
            self.i += 1
            return ("num", v)
        if k != "name" or v in ("AND", "OR", "NOT"):
            raise FormulaError("the formula stops too early" if k == "end" else f"unexpected '{v}'")
        self.i += 1
        if v in FUNCS and self.take("op", "("):
            args = [self.or_()]
            while self.take("op", ","):
                args.append(self.or_())
            self.need(")")
            if len(args) != FUNCS[v]:
                raise FormulaError(f"{v} needs {FUNCS[v]} value(s)")
            if v in WINDOWED and (args[1][0] != "num" or not 0 <= args[1][1] <= MAX_N or args[1][1] % 1):
                raise FormulaError(f"{v}: the number of days must be a whole number up to {MAX_N}")
            return ("fn", v, *args)
        return ("name", v)


def names_in(node: tuple) -> set[str]:
    if node[0] == "name":
        return {node[1]}
    return set().union(*(names_in(x) for x in node[1:] if isinstance(x, tuple))) if len(node) > 1 else set()


def is_series_name(n: str) -> bool:
    return any(p.match(n) for p in (_BAR, _ROLL, _IND, _STOC))


# ── series maths: arrays are (days, stocks), oldest first, right-aligned, NaN before a stock's first bar ─────────
def shift(a: np.ndarray, n: int) -> np.ndarray:
    if n == 0:
        return a
    out = np.full_like(a, np.nan)
    if n < a.shape[0]:
        out[n:] = a[:-n]
    return out


def _roll(a: np.ndarray, n: int, how: str) -> np.ndarray:
    out = np.full_like(a, np.nan)
    if n < 1 or n > a.shape[0]:
        return out
    if how in ("sum", "avg"):
        bad = ~np.isfinite(a)
        s = np.cumsum(np.where(bad, 0.0, a), axis=0)
        b = np.cumsum(bad, axis=0)
        s[n:], b[n:] = s[n:] - s[:-n], b[n:] - b[:-n]
        out[n - 1:] = np.where(b[n - 1:] == 0, s[n - 1:], np.nan)
        return out / n if how == "avg" else out
    w = np.lib.stride_tricks.sliding_window_view(a, n, axis=0)
    out[n - 1:] = w.max(axis=-1) if how == "max" else w.min(axis=-1)      # NaN inside the window -> NaN
    return out


def _smooth(a: np.ndarray, alpha: float, seed: int) -> np.ndarray:
    """Recursive average; starts from the mean of the first ``seed`` values each stock has."""
    out = np.full_like(a, np.nan)
    ok = np.isfinite(a)
    cnt = np.cumsum(ok, axis=0)
    run = np.zeros(a.shape[1])
    val = np.full(a.shape[1], np.nan)
    for i in range(a.shape[0]):
        x, good = a[i], ok[i]
        first = good & (cnt[i] < seed)
        run = np.where(first, run + np.where(good, x, 0), run)
        start = good & (cnt[i] == seed)
        val = np.where(start, (run + np.where(good, x, 0)) / seed,
                       np.where(good & (cnt[i] > seed), val + alpha * (np.where(good, x, 0) - val), val))
        out[i] = np.where(good & (cnt[i] >= seed), val, np.nan)
    return out


class Bars:
    """O H L C V as (days, stocks) float arrays plus a cache of the averages already worked out."""

    def __init__(self, o: np.ndarray, h: np.ndarray, lo: np.ndarray, c: np.ndarray, v: np.ndarray) -> None:
        self.a = {"O": o, "H": h, "L": lo, "C": c, "V": v}
        self.shape = c.shape
        self._memo: dict[str, np.ndarray] = {}

    def series(self, name: str) -> np.ndarray:
        if name not in self._memo:
            with np.errstate(all="ignore"):
                self._memo[name] = self._make(name)
        return self._memo[name]

    def _make(self, name: str) -> np.ndarray:
        if m := _BAR.match(name):
            return shift(self.a[m[1]], int(m[2] or 0))
        if m := _ROLL.match(name):
            n, off, x = int(m[3]), int(m[4] or 0), self.a[m[2]]
            if off:
                return shift(self.series(f"{m[1]}{m[2]}{n}"), off)
            return _smooth(x, 2 / (n + 1), 1) if m[1] == "XAVG" else _roll(x, n, m[1].lower())
        if m := _IND.match(name):
            n, off = int(m[2]), int(m[3] or 0)
            if off:
                return shift(self.series(f"{m[1]}{n}"), off)
            c, h, lo = self.a["C"], self.a["H"], self.a["L"]
            if m[1] == "ADR":
                return (_roll(h / lo, n, "avg") - 1) * 100
            p = shift(c, 1)
            if m[1] == "ATR":
                return _smooth(np.maximum(h - lo, np.maximum(np.abs(h - p), np.abs(lo - p))), 1 / n, n)
            d = c - p
            up = _smooth(np.where(np.isfinite(d), np.maximum(d, 0), np.nan), 1 / n, n)
            dn = _smooth(np.where(np.isfinite(d), np.maximum(-d, 0), np.nan), 1 / n, n)
            return np.where(up + dn > 0, 100 * up / (up + dn), 50.0) + 0 * up
        if m := _STOC.match(name):
            p, k, d = int(m[1]), int(m[2]), int(m[3] or 0)
            if d:
                return _roll(self.series(f"STOC{p}.{k}"), d, "avg")
            hi, lo = self.series(f"MAXH{p}"), self.series(f"MINL{p}")
            raw = np.where(hi > lo, 100 * (self.a["C"] - lo) / (hi - lo), np.where(np.isfinite(hi), 50.0, np.nan))
            return raw if k == 1 else _roll(raw, k, "avg")
        raise FormulaError(f"unknown name '{name}'")


class Formula:
    def __init__(self, text: str) -> None:
        self.text = text
        self.ast = _Parser(text).parse()
        self.names = names_in(self.ast)
        for n in self.names:
            for p in (_ROLL, _IND, _STOC):
                if (m := p.match(n)) and not all(1 <= int(x) <= MAX_N for x in m.groups() if x and x.isdigit()):
                    raise FormulaError(f"'{n}': days must be 1 to {MAX_N}")

    @property
    def fields(self) -> set[str]:
        return {n for n in self.names if not is_series_name(n)}

    def values(self, bars: Bars, fields: Mapping[str, np.ndarray] | None = None) -> np.ndarray:
        """The last day's value per stock (conditions: 1 / 0)."""
        with np.errstate(all="ignore"):
            return np.broadcast_to(self._ev(self.ast, bars, fields or {}), bars.shape)[-1]

    def run(self, bars: Bars, fields: Mapping[str, np.ndarray] | None = None) -> np.ndarray:
        x = self.values(bars, fields)
        return np.isfinite(x) & (x != 0)

    def _ev(self, n: tuple, b: Bars, f: Mapping[str, np.ndarray]) -> np.ndarray:  # noqa: C901, PLR0911, PLR0912
        op = n[0]
        if op == "num":
            return np.full((1, 1), n[1])
        if op == "name":
            if is_series_name(n[1]):
                return b.series(n[1])
            if n[1] not in f:
                raise FormulaError(f"unknown name '{n[1]}'")
            return np.asarray(f[n[1]], dtype=float)[None, :]
        if op == "NOT":
            return 1.0 - self._true(self._ev(n[1], b, f))
        if op == "fn":
            return self._fn(n, b, f)
        x, y = self._ev(n[1], b, f), self._ev(n[2], b, f)
        if op == "AND":
            return self._true(x) * self._true(y)
        if op == "OR":
            return np.maximum(self._true(x), self._true(y))
        if op in ("+", "-", "*", "/"):
            if op == "/":
                return np.where(y != 0, x / np.where(y != 0, y, 1), np.nan)
            return x + y if op == "+" else x - y if op == "-" else x * y
        cmp = {">": np.greater, ">=": np.greater_equal, "<": np.less, "<=": np.less_equal, "=": np.equal,
               "<>": np.not_equal}[op]
        return (cmp(x, y) & np.isfinite(x) & np.isfinite(y)).astype(float)

    @staticmethod
    def _true(x: np.ndarray) -> np.ndarray:
        return (np.isfinite(x) & (x != 0)).astype(float)

    def _fn(self, n: tuple, b: Bars, f: Mapping[str, np.ndarray]) -> np.ndarray:  # noqa: PLR0911
        name, args = n[1], n[2:]
        x = self._ev(args[0], b, f)
        if name == "ABS":
            return np.abs(x)
        if name == "SQR":
            return np.where(x >= 0, np.sqrt(np.abs(x)), np.nan)
        if name == "LOG":
            return np.where(x > 0, np.log(np.where(x > 0, x, 1)), np.nan)
        if name == "IIF":
            return np.where(self._true(x) > 0, self._ev(args[1], b, f), self._ev(args[2], b, f))
        full = np.array(np.broadcast_to(x, b.shape), dtype=float)
        if name in WINDOWED:
            k = int(args[1][1])
            if name == "REF":
                return shift(full, k)
            if name == "COUNTTRUE":
                return _roll(self._true(full), k, "sum")
            return _roll(full, k, name.lower())
        y = np.array(np.broadcast_to(self._ev(args[1], b, f), b.shape), dtype=float)
        px, py = shift(full, 1), shift(y, 1)
        hit = (full > y) & (px <= py) if name == "XUP" else (full < y) & (px >= py)
        return hit.astype(float)


def compile_formula(text: str) -> Formula:
    return Formula(text)
