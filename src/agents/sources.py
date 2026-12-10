"""Turn cited record IDs into sources a person can read: what the record is, and a link.

Labels come from the tool results stored as evidence (what the tools really returned),
not from the model. Links are built only for known public sites, so a model cannot slip
an arbitrary link into the answer.
"""

import json
import re

from src.models import Finding, Source

# Links are only kept when they point at these sites
TRUSTED_LINKS = ("https://www.usaspending.gov/", "https://www.ecfr.gov/")
# CONT_AWD_<contract number>_<agency>_<parent contract>_<parent agency>
AWARD_ID = re.compile(r"^CONT_AWD_([A-Z0-9]+)_")
MAX_LISTED = 5  # contracts named in a query's label


def number_sources(findings: list[Finding], evidence: dict[str, str]) -> list[Source]:
    """One source per cited record, numbered in order of first citation."""
    numbered: dict[str, Source] = {}
    for finding in findings:
        for citation in finding.citations:
            if citation.record_id not in numbered:
                numbered[citation.record_id] = describe(
                    len(numbered) + 1, citation.record_id, evidence.get(citation.record_id, "")
                )
    return list(numbered.values())


def describe(number: int, record_id: str, evidence_text: str) -> Source:
    try:
        record = json.loads(evidence_text)
    except ValueError:
        record = {}
    if not isinstance(record, dict):
        record = {}
    kind, _, rest = record_id.partition(":")
    url = record.get("source_url", "")
    url = url if isinstance(url, str) and url.startswith(TRUSTED_LINKS) else ""
    if kind == "usaspending":
        return _usaspending(number, record_id, rest, record, url)
    if kind == "sql":
        return Source(
            number=number, record_id=record_id, kind="query",
            label=_query_label(record), detail=str(record.get("query", "")).strip(),
        )
    if kind == "ecfr":
        return Source(
            number=number, record_id=record_id, kind="rule",
            label=" ".join(filter(None, [record.get("citation"), record.get("heading")])) or rest,
            detail=f"eCFR, as in force on {record.get('as_of', rest.rsplit(':', 1)[-1])}",
            url=url,
        )
    if kind == "doc":
        return _document(number, record_id, record)
    return Source(number=number, record_id=record_id, kind="other", label=record_id)


def _query_label(record: dict) -> str:
    """Name the contracts a query returned, so the source says what it covers."""
    label = "Query on the VA construction award baseline"
    rows = [r for r in record.get("rows", []) if isinstance(r, dict)]
    contracts = list(dict.fromkeys(str(r["piid"]) for r in rows if r.get("piid")))
    if contracts:
        shown = ", ".join(contracts[:MAX_LISTED])
        more = f" and {len(contracts) - MAX_LISTED} more" if len(contracts) > MAX_LISTED else ""
        return f"{label}: {shown}{more}"
    if rows:
        return f"{label} ({len(rows)} row{'s' if len(rows) != 1 else ''})"
    return label


def _usaspending(number: int, record_id: str, rest: str, record: dict, url: str) -> Source:
    what, _, internal_id = rest.partition(":")
    match = AWARD_ID.match(internal_id)
    contract = record.get("piid") or (match.group(1) if match else internal_id)
    if what == "transactions":
        count = record.get("transaction_count")
        detail = "USAspending transaction history" + (f", {count} actions" if count is not None else "")
        return Source(
            number=number, record_id=record_id, kind="modifications",
            label=f"Modification history of contract {contract}", detail=detail, url=url,
        )
    vendor = record.get("vendor_name")
    return Source(
        number=number, record_id=record_id, kind="award",
        label=f"Award {contract}" + (f" · {vendor}" if vendor else ""),
        detail="USAspending award record", url=url,
    )


def _document(number: int, record_id: str, record: dict) -> Source:
    pages = [p.get("page") for p in record.get("pages", []) if isinstance(p, dict)]
    span = "" if not pages else f"page {pages[0]}" if len(pages) == 1 else f"pages {pages[0]}–{pages[-1]}"
    name = record.get("file_name") or record_id
    detail = f"Solicitation {record.get('solicitation_number', '')} bid document"
    if record.get("doc_type"):
        detail += f" ({record['doc_type']})"
    return Source(
        number=number, record_id=record_id, kind="document",
        label=f"{name}, {span}" if span else str(name), detail=detail + ", from SAM.gov",
    )
