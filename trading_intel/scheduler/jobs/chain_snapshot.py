"""chain_snapshot - retired 2026-12-23 (Mithil "one home per chain").

It saved the evening Convex chain a second time (greeks_chain source convex, 19:10); the 17:00 step oi_chain_eod already
had it. The pages that read that copy use chain_bank/closing.py. The DSM task "trading-intel daily" still names this job, so
it stays as a line that ends at once."""


def main() -> None:
    print("chain_snapshot: retired 2026-12-23, the closing chain has one home (memory/chain_homes.py)")


if __name__ == "__main__":
    main()
