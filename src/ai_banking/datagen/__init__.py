"""Seeded generator of BankB's synthetic data: customers, accounts, postings, planted errors.

Run `python -m ai_banking.datagen --seed 42 --out build` to rebuild everything. The same seed gives
byte-identical output; `evals/golden/MANIFEST.json` records the hashes and a test checks them.
"""
