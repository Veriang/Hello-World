import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    funds: dict  # symbol -> share of each deposit; must add up to 1
    cash_buffer: Decimal  # cash that is never invested
    min_order: Decimal  # leave cash alone until an order is at least this big
    max_per_run: Decimal  # more than this looks wrong: stop, buy nothing

    def __post_init__(self):
        if not self.funds or "REPLACE_ME" in self.funds:
            raise ConfigError("Choose what to invest in: set 'funds' in your config.")
        numbers = [*self.funds.values(), self.cash_buffer, self.min_order, self.max_per_run]
        if not all(n.is_finite() for n in numbers):
            raise ConfigError("Every amount must be an ordinary number.")
        if any(w <= 0 for w in self.funds.values()) or sum(self.funds.values()) != 1:
            raise ConfigError("Fund shares must be positive and add up to exactly 1.")
        if self.cash_buffer < 0 or self.min_order <= 0 or self.max_per_run < self.min_order:
            raise ConfigError("Need cash_buffer >= 0 and 0 < min_order <= max_per_run.")


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        return Config(
            funds={s: Decimal(str(w)) for s, w in raw["funds"].items()},
            **{k: Decimal(str(raw[k])) for k in ("cash_buffer", "min_order", "max_per_run")},
        )
    except (OSError, KeyError, AttributeError, InvalidOperation, json.JSONDecodeError) as e:
        raise ConfigError(f"Cannot read config {path}: {e!r}") from e
