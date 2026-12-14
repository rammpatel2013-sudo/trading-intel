"""Manual / one-off job (2026-12-14): rebuild the VIX tab variance-stack history file var_stack.json.

The evening index_skew job already does this after it stores the day's row, so there is NO DSM task for this module:
    bash scripts/nas/run_job.sh var_stack
Reads index_skew_daily + vix_data (trading_intel/vol/var_stack_history.py). Idempotent.
"""

from __future__ import annotations

from trading_intel.vol.var_stack_history import main

if __name__ == "__main__":
    main()
