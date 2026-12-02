"""Entry point: ``python -m payout_reconciler <command>``."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
