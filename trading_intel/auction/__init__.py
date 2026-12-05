"""Auction and options read for S&P (ES / SPX) and Nasdaq (NQ / NDX) - created 2026-12-05.

Mithil 12/05: "i like his auction and options read for s&p and nasdaq ... can we have all data to create report
just like his". Morning page in the style of another trader's "Auction and options read for S&P and Nasdaq".

  profile.py   auction maths on 15-minute futures bars (value areas, POC, poor highs / lows, singles, gaps, OTF)
  levels.py    option levels from the closing chain (gamma by strike, flips by scope, pin, max pain, walls, sigma)
  context.py   vol complex, IV by expiry, world tape, calendar (loaders, every one fails soft)
  read.py      the four scenarios, the level ladder and the weighed evidence (fixed rules + sentence templates)
  grade.py     scores the morning's scenarios against the session that followed
  page.py / charts.py   the phone-first HTML page (inline SVG, CSS-only tabs: reads fully with scripts off)

Descriptors, not signals (rule 4). No AI anywhere (rule 7): every sentence is a template filled from numbers.
"""
