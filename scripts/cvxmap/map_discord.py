"""
map_discord.py - post the day's SPX MAP to Discord. Created 2026-12-17 (Mithil: "automate this and post in
discord - only map, no line; line n level is separate post").

The nightly replay (cvx_replay.py) steps the cockpit page through the session. At the first minute the
Convex feed has data (normally 09:31) and at 16:00 it takes two map-only pictures off the page itself:
  * Gamma - 0DTE book, OI + today's volume
  * Vanna - All book,  OI + today's volume
AM level lines, cones and the gap lines are switched off for these shots (the price path stays). The
levels go out as a second, text-only post: per SPX / SPY / QQQ the page's own trio-card numbers (gamma
side, zero line, vol flip, flow since open) at both times, then the AM level list.

Channel: DISCORD_VEX_WEBHOOK_URL (the "map" channel, Mithil 2026-12-17).

Re-send a finished day by hand (reads reports/replay/<ymd>/discord/shots.json):
  python scripts/cvxmap/map_discord.py --date 20261217
"""
import argparse
import datetime
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIMIT = 1900                     # Discord caps a message at 2000 characters
SYMS = ("SPX", "SPY", "QQQ")


def log(msg):
    print("[map_discord] %s" % msg, flush=True)


def webhook():
    """DISCORD_VEX_WEBHOOK_URL from Settings (.env), else the environment. '' when not set."""
    try:
        sys.path.insert(0, str(HERE.parent.parent))
        from trading_intel.config import Settings
        v = Settings().DISCORD_VEX_WEBHOOK_URL.get_secret_value()
        if v:
            return v.strip()
    except Exception:
        pass
    return (os.environ.get("DISCORD_VEX_WEBHOOK_URL") or "").strip()


# ------------------------------------------------------------------ text
def _row(card, label):
    for k, v in card.get("rows") or []:
        if k.strip().lower().startswith(label):
            return " ".join(str(v).split())
    return None


def card_line(card):
    """One line per symbol from the page's own trio card: 'SPX 6910 · Gamma Long · Zero line 6922 (price below) ...'."""
    name = " ".join(str(card.get("name") or "").split())
    parts = [name]
    g = _row(card, "gamma")
    if g:
        parts.append("Gamma **%s**" % g)
    z, side = _row(card, "zero line"), _row(card, "price vs zero")
    if z:
        parts.append("Zero line %s%s" % (z, " (price %s)" % side if side and side != "–" else ""))
    vf = _row(card, "vol flip")
    if vf:
        parts.append("Vol flip %s" % vf)
    fl = _row(card, "flow since open")
    if fl:
        parts.append("Flow %s" % fl)
    return " · ".join(parts)


def levels_text(day_iso, shots, late_note=None):
    """The second post: lines and levels, plain words. Returns a list of messages, each <= LIMIT chars."""
    d = datetime.date.fromisoformat(day_iso)
    out = ["**SPX MAP — lines & levels · %s**" % d.strftime("%a %d %b %Y")]
    if late_note:
        out.append("⚠ " + late_note)
    for s in shots:
        lv = s.get("levels") or {}
        out.append("")
        out.append("__%s ET__" % s["t"])
        cards = {str(c.get("name", "")).split(" ")[0]: c for c in lv.get("cards") or []}
        n = 0
        for sym in SYMS:
            if sym in cards:
                out.append(card_line(cards[sym]))
                n += 1
        if not n:
            out.append("(no card numbers at this minute)")
    am = next((s["levels"].get("am") for s in reversed(shots) if (s.get("levels") or {}).get("am")), None)
    if am:
        src = next(((s.get("levels") or {}).get("amSrc") for s in shots if (s.get("levels") or {}).get("amSrc")), "")
        out.append("")
        out.append("__AM levels (SPX%s)__" % (", " + src if src else ""))
        for x in am:
            out.append("%s  %s" % (format(int(round(x["v"])), ","), " ".join(str(x.get("label", "")).split())))
    out.append("")
    out.append("_Zero line = where dealer gamma changes sign: above it dealers calm moves, below it they push them. "
               "Vol flip = where vanna changes sign. Gamma: 0DTE book; vanna: All book; OI + today's volume; "
               "naive dealer sign (customers long puts, short calls)._")
    msgs, cur = [], ""
    for line in out:
        if len(cur) + len(line) + 1 > LIMIT and cur:
            msgs.append(cur.rstrip())
            cur = ""
        cur += line + "\n"
    if cur.strip():
        msgs.append(cur.rstrip())
    return msgs


# ------------------------------------------------------------------ pictures
def _font(size):
    from PIL import ImageFont
    for f in ("DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "arialbd.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def combine(gamma_png, vanna_png, title, out_png):
    """Gamma | Vanna side by side under one big title bar. Returns out_png, or None if Pillow is missing."""
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    g, v = Image.open(gamma_png).convert("RGB"), Image.open(vanna_png).convert("RGB")
    h = max(g.height, v.height)
    gap, bar, sub = 16, 64, 40
    W = g.width + v.width + gap
    im = Image.new("RGB", (W, h + bar + sub), (11, 18, 32))
    dr = ImageDraw.Draw(im)
    dr.text((16, 12), title, fill=(255, 255, 255), font=_font(34))
    f2 = _font(26)
    dr.text((16, bar + 4), "Gamma · 0DTE · OI + vol", fill=(125, 211, 252), font=f2)
    dr.text((g.width + gap + 16, bar + 4), "Vanna · All · OI + vol", fill=(251, 191, 36), font=f2)
    im.paste(g, (0, bar + sub))
    im.paste(v, (g.width + gap, bar + sub))
    im.save(out_png, optimize=True)
    return out_png


# ------------------------------------------------------------------ send
def post(url, content, files=()):
    """One webhook message, optional PNG attachments. True on 2xx."""
    import httpx
    payload = {"username": "trading-intel MAP", "content": content[:2000]}
    try:
        if files:
            payload["attachments"] = [{"id": i, "filename": Path(f).name} for i, f in enumerate(files)]
            mp = [("files[%d]" % i, (Path(f).name, Path(f).read_bytes(), "image/png")) for i, f in enumerate(files)]
            r = httpx.post(url, data={"payload_json": json.dumps(payload)}, files=mp, timeout=60)
        else:
            r = httpx.post(url, json=payload, timeout=30)
        if r.status_code >= 300:
            log("post failed %s: %s" % (r.status_code, r.text[:200]))
            return False
        return True
    except Exception as exc:
        log("post failed: %s" % exc)
        return False


def send(day_iso, shots, out_dir, url=None, late_note=None):
    """Post 1 = the map pictures (one per time), post 2 = lines & levels. Returns (pictures_ok, levels_ok)."""
    url = url if url is not None else webhook()
    if not url:
        log("DISCORD_VEX_WEBHOOK_URL not set - nothing posted")
        return False, False
    if not shots:
        log("no map shots - nothing posted")
        return False, False
    d = datetime.date.fromisoformat(day_iso)
    out_dir = Path(out_dir)
    pics = []
    for s in shots:
        ttl = "SPX MAP · %s · %s ET" % (d.strftime("%a %d %b"), s["t"])
        fp = combine(s["gamma"], s["vanna"], ttl, str(out_dir / ("map_%s.png" % s["t"].replace(":", ""))))
        pics.append([fp] if fp else [s["gamma"], s["vanna"]])
    head = "**SPX MAP · %s** — %s. Gamma 0DTE (left), Vanna All (right), OI + today's volume. Lines and levels in the next post." % (
        d.strftime("%a %d %b %Y"), " and ".join("%s ET" % s["t"] for s in shots))
    if late_note:
        head += "\n⚠ " + late_note
    files = [f for p in pics for f in p]
    ok1 = post(url, head, files[:10])
    ok2 = True
    for m in levels_text(day_iso, shots, late_note):
        ok2 = post(url, m) and ok2
    log("discord: pictures %s, levels %s" % ("sent" if ok1 else "FAILED", "sent" if ok2 else "FAILED"))
    return ok1, ok2


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="YYYYMMDD")
    ap.add_argument("--out", default=str(HERE.parent.parent / "reports" / "replay"))
    a = ap.parse_args(argv)
    ddir = Path(a.out) / a.date / "discord"
    j = json.load(open(ddir / "shots.json", encoding="utf-8"))
    ok1, ok2 = send(j["day"], j["shots"], ddir, late_note=j.get("late_note"))
    return 0 if (ok1 and ok2) else 1


if __name__ == "__main__":
    sys.exit(main())
