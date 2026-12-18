"""Read a locally-held triage workbook into records and ground-truth labels.

The workbook this was built against is an internal working document: it carries
colleague names, commercial positions and cost sizing alongside the triage
decisions. None of that is needed to evaluate a classifier, so none of it is
read here. Only the published fields and the label come out, and the output
belongs in private/, which is git-ignored.

    python -m src.cli load "~/path/Regs Triage.xlsx"
"""

from __future__ import annotations

import json
from pathlib import Path

import openpyxl

from .records import Record, extract_reference

# (sheet name, label, column index of 'Ref and Title')
# The no-review sheet has one fewer leading column than the other two.
LABEL_SHEETS = [
    ("1 - Urgent Review Needed", "urgent", 2),
    ("2 - Needs Later Review", "later", 2),
    ("3 - No review needed", "none", 1),
]

# Source sheet carrying the published summaries.
MODS_SHEET = "1.Code Mods Triage "
MODS_COLUMNS = {"code": 1, "change_type": 2, "title": 3, "proposer": 4,
                "date_raised": 5, "summary": 6, "governance_path": 7, "status": 9}

SKIP_MARKERS = ("PASTE", "Ref and Title", "DONT EDIT")


def _is_record_title(value) -> bool:
    return (
        isinstance(value, str)
        and len(value.strip()) > 12
        and not any(marker in value for marker in SKIP_MARKERS)
    )


def _clean(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    # Cached formula errors appear as #NAME?, #REF! and friends.
    if not text or text.startswith("#"):
        return None
    return text


def load(path: str | Path) -> tuple[list[Record], dict[str, str]]:
    """Return (records, {uid: label}).

    Records are keyed by code reference where one exists, otherwise by title, so
    a labelled row and its summary in the source sheet join up.
    """
    book = openpyxl.load_workbook(Path(path).expanduser(), read_only=True, data_only=True)

    # Published detail, keyed the same way as the labels.
    detail: dict[str, dict] = {}
    if MODS_SHEET in book.sheetnames:
        for row in book[MODS_SHEET].iter_rows(values_only=True):
            title = row[MODS_COLUMNS["title"]] if len(row) > MODS_COLUMNS["title"] else None
            if not _is_record_title(title):
                continue
            title = title.strip()
            key = extract_reference(title) or title
            detail[key] = {
                field: _clean(row[idx]) if len(row) > idx else None
                for field, idx in MODS_COLUMNS.items()
            }

    records: list[Record] = []
    labels: dict[str, str] = {}
    seen: set[str] = set()

    for sheet_name, label, title_col in LABEL_SHEETS:
        if sheet_name not in book.sheetnames:
            continue
        for row in book[sheet_name].iter_rows(values_only=True):
            title = row[title_col] if len(row) > title_col else None
            if not _is_record_title(title):
                continue
            title = title.strip()
            uid = extract_reference(title) or title
            if uid in seen:
                continue            # a row appearing on two sheets: first wins
            seen.add(uid)

            extra = detail.get(uid, {})
            records.append(Record(
                uid=uid,
                title=extra.get("title") or title,
                code=extra.get("code"),
                change_type=extra.get("change_type"),
                proposer=extra.get("proposer"),
                date_raised=extra.get("date_raised"),
                status=extra.get("status"),
                governance_path=extra.get("governance_path"),
                summary=extra.get("summary") or "",
            ))
            labels[uid] = label

    book.close()
    return records, labels


def write(records: list[Record], labels: dict[str, str], out_dir: str | Path) -> None:
    """Write to private/ — git-ignored, because the labels are not ours to publish."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "records.json").write_text(
        json.dumps([r.to_dict() for r in records], indent=1))
    (out / "labels.json").write_text(json.dumps(labels, indent=1))


def read(out_dir: str | Path) -> tuple[list[Record], dict[str, str]]:
    out = Path(out_dir)
    records = [Record(**d) for d in json.loads((out / "records.json").read_text())]
    labels = json.loads((out / "labels.json").read_text())
    return records, labels
