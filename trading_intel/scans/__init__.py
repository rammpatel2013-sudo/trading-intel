"""Stock scans for the charts page (2026-12-22): TC2000-style formulas, one list of scans, one engine.

formula.py   reads a formula ("c/c1>=1.04 and v>v1") and runs it over every stock at once
registry.py  THE list of scans (Stockbee, Dr. Wish, jfsrev, Mithil) - each one is a formula string
fields.py    per-stock numbers a formula can use that need more than ~a year of daily bars (green line, RWB, strength)
The page runs the same formulas in the browser (scripts/cvxmap/charts_formula.js); tests/scans keeps the two equal.
Descriptors only (rule 4): a scan finds charts to look at, it is not a tested signal.
"""
