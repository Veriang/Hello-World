# Hello-World

Hi everyone, I'm Verian

I'm sending cookies to the alliens. JK

## autoinvest (simulation only)

Splits new cash in a personal account between the funds you choose. It uses a
fake broker with made-up prices, so no real money moves.

```bash
cp config.example.json config.json   # then set "funds"; shares must add up to 1
python3 -m autoinvest --monthly 50 --years 18
python3 -m pytest
```

It stops and buys nothing new if cash exceeds `max_per_run`, an order is
rejected or still open, or another run is in progress.
