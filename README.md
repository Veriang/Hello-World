# Hello-World

Hi everyone, I'm Verian

I'm sending cookies to the alliens. JK

## autoinvest (simulation only)

A personal investing app: set a monthly amount and a mix, and each deposit is
split between an S&P 500 fund (SPYM) and a bond fund (BND). No real money
moves. It needs Python 3.9 or newer and nothing else.

- **Real prices** follows the calendar using closing prices from Yahoo
  Finance's unofficial feed. You can start in the past to replay real history.
- **Made-up prices** lets you skip ahead and crash the market.

```bash
python3 -m autoinvest.web
```

Then open http://localhost:8000. Your practice account is saved in
`paper-data/`, which git ignores because this repository is public.

Run the tests with `python3 -m pytest` (needs pytest).

### Alpaca practice account

Places the monthly plan in an Alpaca paper account, at most once a month. Keys
are saved in `~/.config/autoinvest/`, outside this repository.

```bash
python3 -m autoinvest.alpaca connect
python3 -m autoinvest.alpaca invest --monthly 100 --mix 80
python3 -m autoinvest.alpaca status
```

There is also a command-line projection using your own funds:

```bash
cp config.example.json config.json   # then set "funds"; shares must add up to 1
python3 -m autoinvest --monthly 50 --years 18
```

Each order is logged before it is sent, so an interrupted run never buys twice.
Buying stops if an order is rejected or still open, or if there is more cash
than the safety limit.
