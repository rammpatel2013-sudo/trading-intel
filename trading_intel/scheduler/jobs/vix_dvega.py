"""Manual / one-off job (2026-12-13): rebuild the VIX tab "Dealer vega" history file from the stored VIX chain.

The evening vix_options job already does this after it stores the chain, so there is NO DSM task for this module;
it exists so a ship bat or a person can refresh the file without pulling a new chain:
    bash scripts/nas/run_job.sh vix_dvega
Reads vix_options_chain + vix_data, writes the cockpit file vix_dvega.json (trading_intel/vol/vix_dealer_vega.py).
Idempotent: the whole history is rebuilt from the database each run.
"""

from __future__ import annotations

from trading_intel.vol.vix_dealer_vega import main

if __name__ == "__main__":
    main()
