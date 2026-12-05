"""report_pages - created 2026-12-04. The Telegram reports in the standard look (trading_intel/report_style.py).

One module per report, each a pure ``render(data) -> str`` over the SAME data the old page used (the script's own
collect step). The scripts in scripts/*_report.py keep their data code and call these. Descriptor only (rule 4).
"""
