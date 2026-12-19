"""The assistant's client for the core banking API."""

from datetime import date
from typing import Any

import httpx2

from core_banking.schemas import CorrectionRequest, CorrectionResult, PostingList, PostingOut
from core_banking.signing import HEADER, sign


class CoreBankingError(RuntimeError):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"core banking answered {status}: {detail}")
        self.status = status
        self.detail = detail


class CoreBankingClient:
    def __init__(
        self, base_url: str, *, secret: str | None = None, http: httpx2.Client | None = None
    ) -> None:
        self._http = http or httpx2.Client(base_url=base_url, timeout=15.0)
        self._secret = secret

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            response = self._http.get(path, params=params)
        except httpx2.TransportError as exc:
            raise CoreBankingError(503, f"core banking is unreachable: {exc}") from exc
        if response.status_code >= 400:
            raise CoreBankingError(response.status_code, response.text)
        return response.json()

    def postings(
        self,
        *,
        branch: str | None = None,
        day: date | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        account: str | None = None,
        family: str | None = None,
        limit: int = 500,
    ) -> PostingList:
        params = {
            "branch": branch,
            "date": day.isoformat() if day else None,
            "date_from": date_from.isoformat() if date_from else None,
            "date_to": date_to.isoformat() if date_to else None,
            "account": account,
            "family": family,
            "limit": limit,
        }
        query = {k: v for k, v in params.items() if v is not None}
        return PostingList.model_validate(self._get("/postings", query))

    def posting(self, posting_id: str) -> PostingOut:
        return PostingOut.model_validate(self._get(f"/postings/{posting_id}"))

    def corrections(self, posting_id: str) -> list[PostingOut]:
        return [
            PostingOut.model_validate(p) for p in self._get(f"/postings/{posting_id}/corrections")
        ]

    def post_correction(self, request: CorrectionRequest) -> list[str]:
        """Only `ai_banking.corrections.post_entry` calls this (non-negotiable 2)."""
        if not self._secret:
            raise CoreBankingError(503, "CORE_BANKING_SECRET is not set; cannot sign")
        body = request.model_dump(mode="json")
        try:
            response = self._http.post(
                "/corrections", json=body, headers={HEADER: sign(self._secret, body)}
            )
        except httpx2.TransportError as exc:
            raise CoreBankingError(503, f"core banking is unreachable: {exc}") from exc
        if response.status_code >= 400:
            raise CoreBankingError(response.status_code, response.text)
        return CorrectionResult.model_validate(response.json()).posted
