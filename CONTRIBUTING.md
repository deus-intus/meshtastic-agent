# Contributing

1. Branch from `main`.
2. Keep the offline proof suite green: `python3 test_meshtastic_suite.py`.
3. No secrets in commits (HMAC keys, gateway tokens).
4. Open a PR; CI must pass before merge.

Style: standard library first; avoid new heavy dependencies without a clear reason.
