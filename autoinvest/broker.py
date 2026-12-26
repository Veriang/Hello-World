from decimal import Decimal


class BrokerUnavailable(Exception):
    """No answer. The order may or may not have been placed."""


class SimBroker:
    """Fake brokerage with made-up prices. A real adapter needs the same two methods:

    cash() -> Decimal
    submit(order_id, symbol, dollars) -> "filled" | "open" | "rejected"

    submit must be idempotent: repeating an order_id returns that order's
    current status and never buys twice.
    """

    def __init__(self, prices, cash="0"):
        self.prices = dict(prices)
        self.balance = Decimal(cash)
        self.shares = {}
        self.orders = {}

    def deposit(self, dollars):
        self.balance += Decimal(dollars)

    def cash(self):
        return self.balance

    def submit(self, order_id, symbol, dollars):
        if order_id not in self.orders:
            if symbol not in self.prices or dollars > self.balance:
                self.orders[order_id] = "rejected"
            else:
                self.balance -= dollars
                self.shares[symbol] = self.shares.get(symbol, Decimal(0)) + dollars / self.prices[symbol]
                self.orders[order_id] = "filled"
        return self.orders[order_id]

    def value(self):
        return self.balance + sum(n * self.prices[s] for s, n in self.shares.items())
