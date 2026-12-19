"""A stand-in for BankB's core banking system (FR-7): the ledger behind a REST API.

It is a separate service: the assistant reads postings through it and can write only one thing,
a correction (red reversal plus correct entry, POL-024), signed with an approval it cannot forge
without the shared secret.
"""
