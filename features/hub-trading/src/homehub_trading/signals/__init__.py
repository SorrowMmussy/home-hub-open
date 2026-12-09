"""Signal engines: pure, deterministic functions (bars and fundamentals in, signals out).

No network, no clock, no randomness, no LLM. Every engine only looks at data up to the decision
day's close (see ``tests/test_no_lookahead.py``).
"""
