"""An offline stand-in for the agent model, for tests and CI. It reads the request with regular
expressions, calls check_postings once (or drafts and submits a correction), then finishes with
whatever the tool found. It measures the plumbing, never the model."""

import json
import re
from collections.abc import Mapping
from datetime import date, timedelta

FAMILIES = {
    "cash": "cash",
    "transfer": "transfers",
    "interbranch": "interbranch",
    "card": "cards",
    "fee": "fees",
    "deposit": "deposits",
    "loan": "loans",
    "payroll": "payroll",
    "administrative expense": "expenses",
}
MONTHS = {date(2026, m, 1).strftime("%B"): m for m in range(1, 13)}


def _scope(request: str) -> dict[str, str]:
    scope: dict[str, str] = {}
    if m := re.search(r"posting (P\d{7})", request):
        return {"posting_id": m[1]}
    if m := re.search(r"branch (B0\d)", request):
        scope["branch"] = m[1]
    if m := re.search(r"for (\d{1,2}) (\w+) (\d{4})", request):
        scope["date"] = date(int(m[3]), MONTHS[m[2]], int(m[1])).isoformat()
    elif m := re.search(r" in (\w+) (\d{4})", request):
        first = date(int(m[2]), MONTHS[m[1]], 1)
        last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        scope |= {"date_from": first.isoformat(), "date_to": last.isoformat()}
    if m := re.search(r"on account (\d{4})", request):
        scope["account"] = m[1]
    if (m := re.search(r"Check the ([a-z ]+?) postings", request)) and m[1] in FAMILIES:
        scope["family"] = FAMILIES[m[1]]
    return scope


def _reply(
    tool: str,
    arguments: Mapping[str, object],
    answer: str = "",
    findings: list[dict[str, str]] | None = None,
) -> str:
    return json.dumps(
        {
            "thought": "scripted",
            "tool": tool,
            "arguments": json.dumps(arguments),
            "answer": answer,
            "findings": findings or [],
        }
    )


def scripted_agent(system: str, user: str) -> str:
    request = user.split("<request>\n", 1)[-1].split("\n</request>", 1)[0]
    results = [
        json.loads(r) for r in re.findall(r"<tool_result>\n(.*?)\n</tool_result>", user, re.S)
    ]
    if m := re.search(r"Correct posting (P\d{7})", request):
        if not results:
            return _reply("draft_correction", {"posting_id": m[1], "note": "Scripted correction"})
        if len(results) == 1 and "draft" in results[0]:
            return _reply("submit_correction", {"draft_id": results[0]["draft"]["draft_id"]})
        return _reply("finish", {}, answer=f"Correction of {m[1]}: {json.dumps(results[-1])}")
    if not results:
        return _reply("check_postings", _scope(request))
    found = results[-1].get("violations", [])
    findings = [
        {
            "posting_id": v["posting_id"],
            "kind": v["kind"],
            "rule": v["rule"],
            "explanation": v["detail"],
        }
        for v in found
    ]
    return _reply("finish", {}, answer=f"{len(findings)} violations found.", findings=findings)
