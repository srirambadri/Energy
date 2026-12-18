"""Core types.

A Record is what the classifier sees: published fields only. A Prediction is
what it returns. Labels live separately and never travel with the records.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

LABELS = ("urgent", "later", "none")
ABSTAIN = "abstain"
ALL_OUTPUTS = LABELS + (ABSTAIN,)

# Severity order, used when collapsing a tie toward the more cautious answer.
SEVERITY = {"none": 0, "later": 1, "urgent": 2}

# Reference patterns across the GB codes: BSC (P), CUSC (CMP), DCUSA (DCP),
# UNC and IGT UNC, SEC, REC, MRA (MP), plus gas XRN change references.
REFERENCE = re.compile(
    r"\b((?:P|CP|CMP|DCP|UNC|IGT\s?UNC|SEC|REC|MP|CSS|XRN|ORD)\s?\d{2,5}[A-Z]{0,2})\b",
    re.IGNORECASE,
)


def extract_reference(text: str | None) -> str | None:
    """'P412 'Ensuring non-BM…'' -> 'P412'. None if the text carries no reference."""
    if not text:
        return None
    match = REFERENCE.search(text)
    return match.group(1).upper().replace(" ", "") if match else None


@dataclass(frozen=True)
class Record:
    """One modification or regulatory publication, published fields only."""

    uid: str
    title: str
    source: str | None = None          # Ofgem, DESNZ, BSC, CUSC, …
    code: str | None = None            # BSC, UNC, DCUSA, SEC, CUSC, REC, Grid Code
    change_type: str | None = None     # code modification, consultation, issue
    proposer: str | None = None
    date_raised: str | None = None
    status: str | None = None          # Assessment, Rejected, Withdrawn, Implemented…
    governance_path: str | None = None
    summary: str = ""

    @property
    def reference(self) -> str | None:
        return extract_reference(self.title) or extract_reference(self.uid)

    @property
    def has_reference(self) -> bool:
        return self.reference is not None

    def as_prompt_block(self) -> str:
        """The text the model is given. Deliberately only published fields."""
        lines = [f"Title: {self.title}"]
        for label, value in (
            ("Code", self.code),
            ("Source", self.source),
            ("Change type", self.change_type),
            ("Proposer", self.proposer),
            ("Date raised", self.date_raised),
            ("Status", self.status),
            ("Governance path", self.governance_path),
        ):
            if value:
                lines.append(f"{label}: {value}")
        lines.append(f"Summary: {self.summary.strip() or '(none published)'}")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Prediction:
    uid: str
    label: str                          # one of ALL_OUTPUTS
    confidence: float | None = None     # 0-1, if the classifier reports one
    evidence: str = ""                  # quoted span that drove the decision
    reason: str = ""
    classifier: str = ""
    raw: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.label not in ALL_OUTPUTS:
            raise ValueError(f"{self.label!r} is not one of {ALL_OUTPUTS}")

    def to_dict(self) -> dict:
        data = asdict(self)
        data.pop("raw", None)
        return data
