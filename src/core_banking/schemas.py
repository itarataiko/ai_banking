"""The core banking API's request and response models."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class PostingIn(BaseModel):
    posting_date: date
    branch: str
    document_number: str
    operation: str
    debit_account: str
    debit_analytical: str
    credit_account: str
    credit_analytical: str
    amount: Decimal
    currency: str
    payment_purpose: str = ""
    counterparty_name: str = ""
    counterparty_iban: str = ""


class PostingOut(PostingIn):
    posting_id: str
    family: str
    created_by: str
    approved_by: str = ""
    entry_type: str = "regular"
    corrects: str = ""
    approval_id: str = ""


class PostingList(BaseModel):
    postings: list[PostingOut]
    total: int
    truncated: bool


class Approval(BaseModel):
    approval_id: str = Field(min_length=8, max_length=64)
    draft_id: str
    approved_by: str  # the chief accountant's employee id
    approved_at: datetime


class CorrectionRequest(BaseModel):
    original_posting_id: str
    reversal: PostingIn
    # One correct entry; or two when the original skipped a transit account (3739, 2924):
    # customer -> transit, then transit -> settlement account.
    corrections: list[PostingIn] = Field(min_length=1, max_length=2)
    note: str = Field(min_length=10, max_length=2000)
    created_by: str  # the employee who drafted it
    approval: Approval


class CorrectionResult(BaseModel):
    posted: list[str]
