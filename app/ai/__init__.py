"""Claude API access. app/ai/client.py is the ONLY module allowed to talk to the Anthropic API; every call
goes through the enforced monthly budget in app/ai/budget.py (a static test checks this)."""
