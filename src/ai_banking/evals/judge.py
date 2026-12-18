"""The judge: a model other than the one that answers grades correctness and groundedness.
Its verdicts are sampled for a human check; see judge_review.csv in each report.
"""

from dataclasses import dataclass

from ai_banking.llm.base import ChatModel
from ai_banking.rag.answer import parse_json
from ai_banking.rag.prompts import source_block
from ai_banking.rag.retrieve import Hit

JUDGE_VERSION = "judge-v2"

CORRECTNESS_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["correct", "incorrect"]},
        "reason": {"type": "string"},
    },
    "required": ["verdict", "reason"],
    "additionalProperties": False,
}

GROUNDEDNESS_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"claim": {"type": "string"}, "supported": {"type": "boolean"}},
                "required": ["claim", "supported"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["claims"],
    "additionalProperties": False,
}

CORRECTNESS_SYSTEM = """\
You grade answers to questions about a bank's internal accounting policies against a reference \
answer. The answer is correct if it gives the same rule as the reference for what the question \
asks: the same accounts, amounts, limits, dates, periods, roles and conditions. Extra detail is \
fine unless it contradicts the reference. A refusal or "not covered" is incorrect when the \
reference gives an answer.

Reply with JSON only: {"verdict": "correct" or "incorrect", "reason": "<one sentence>"}"""

GROUNDEDNESS_SYSTEM = """\
You check whether an answer is supported by the sources it was given. Split the answer into its \
factual claims; skip citations and statements that the policies do not cover something. For each \
claim decide whether the sources state it or directly imply it.

Reply with JSON only: {"claims": [{"claim": "<claim>", "supported": true or false}]}"""


@dataclass(frozen=True)
class Verdict:
    correct: bool | None  # None: the judge's reply could not be read
    reason: str


@dataclass(frozen=True)
class Grounding:
    claims: list[tuple[str, bool]]
    readable: bool

    @property
    def supported(self) -> int:
        return sum(1 for _, ok in self.claims if ok)


def judge_correctness(
    judge: ChatModel,
    question: str,
    as_of: str,
    reference: str,
    facts: list[str],
    answer: str,
) -> Verdict:
    user = (
        f"Question date: {as_of}\n<question>\n{question}\n</question>\n"
        f"<reference>\n{reference}\nKey facts: {'; '.join(facts) or 'none'}\n</reference>\n"
        f"<answer>\n{answer}\n</answer>"
    )
    reply = judge.complete(CORRECTNESS_SYSTEM, user, max_tokens=200, schema=CORRECTNESS_SCHEMA)
    data = parse_json(reply.text)
    if data is None or data.get("verdict") not in ("correct", "incorrect"):
        return Verdict(None, "unreadable judge reply")
    return Verdict(data["verdict"] == "correct", str(data.get("reason", "")))


def judge_groundedness(judge: ChatModel, sources: list[Hit], answer: str) -> Grounding:
    blocks = "\n".join(
        source_block(
            f"S{i}",
            h.doc_id,
            h.version,
            ", ".join(h.sections),
            h.title,
            f"{h.effective_from} to {h.effective_to or 'now'}",
            h.content,
        )
        for i, h in enumerate(sources, start=1)
    )
    user = f"<sources>\n{blocks}\n</sources>\n<answer>\n{answer}\n</answer>"
    reply = judge.complete(GROUNDEDNESS_SYSTEM, user, max_tokens=600, schema=GROUNDEDNESS_SCHEMA)
    data = parse_json(reply.text)
    if data is None or not isinstance(data.get("claims"), list):
        return Grounding([], False)
    claims = [
        (str(c.get("claim", "")), bool(c.get("supported")))
        for c in data["claims"]
        if isinstance(c, dict)
    ]
    return Grounding(claims, True)
