import argparse
import os
import sys
import tempfile
from decimal import Decimal

from . import config, engine
from .broker import SimBroker

RATES = ("0.04", "0.07", "0.10")  # assumptions, not forecasts


def simulate(cfg, monthly, years, rate):
    """Run the real engine monthly, with made-up prices growing at a steady rate."""
    growth = (1 + Decimal(rate)) ** (Decimal(1) / 12)
    broker = SimBroker({s: Decimal(100) for s in cfg.funds})
    with tempfile.TemporaryDirectory() as d:
        for _ in range(years * 12):
            broker.deposit(monthly)
            engine.run_once(broker, cfg, os.path.join(d, "sim.db"))
            broker.prices = {s: p * growth for s, p in broker.prices.items()}
    return broker.value()


def main():
    p = argparse.ArgumentParser(prog="autoinvest", description="Simulation only: no real money moves.")
    p.add_argument("--config", default="config.json")
    p.add_argument("--monthly", type=Decimal, required=True, help="deposit per month, in dollars")
    p.add_argument("--years", type=int, required=True)
    a = p.parse_args()
    if not a.monthly.is_finite() or a.monthly <= 0 or a.years <= 0:
        p.error("--monthly and --years must be positive")
    try:
        cfg = config.load(a.config)
        print(f"You put in: ${a.monthly * a.years * 12:,.2f}")
        for r in RATES:
            print(f"  at {Decimal(r):.0%} a year: ${simulate(cfg, a.monthly, a.years, r):,.2f}")
    except (config.ConfigError, engine.Halted) as e:
        sys.exit(f"Stopped: {e}")
    print("Steady made-up growth, before inflation, taxes and fees. Real markets fall, sometimes by half.")


if __name__ == "__main__":
    main()
