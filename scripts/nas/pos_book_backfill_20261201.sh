#!/bin/sh
# pos_book_backfill_20261201.sh (created 2026-11-30, batch2 R1) - re-signs pos_book_daily from 2026-08-01 with the
# named single-leg player rule. Queued by ship_20261201_batch2.bat; waits until 00:30 UTC (19:30 ET) so it does not
# compete with the live collector on the 2-core NAS. Log: ~/ti_pos_book.log (run_job.sh). One-shot; delete after.
while :; do T=$(date -u +%H%M); [ "$T" -ge 0030 ] && [ "$T" -lt 0600 ] && break; sleep 60; done
bash /var/services/homes/drmithil/trading-intel/scripts/nas/run_job.sh pos_book --backfill --no-telegram
