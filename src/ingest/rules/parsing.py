"""Turns eCFR section XML into text. Shared by the live get_rule tool and the indexer."""

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass

# Inline tags (italics etc.) stay inside their paragraph
INLINE_TAGS = {"I", "B", "E", "SU", "SUB", "SUP", "FR", "FTREF", "AC"}


@dataclass
class ParsedSection:
    number: str  # e.g. "52.243-4"
    rulebook: str  # e.g. "FAR"
    citation: str  # e.g. "FAR 52.243-4"
    heading: str
    text: str  # one paragraph per line


def _collect(element: ET.Element, paragraphs: list[str]) -> None:
    if element.tag == "HEAD":
        return  # returned separately
    blocks = [child for child in element if child.tag not in INLINE_TAGS]
    if not blocks:
        text = " ".join("".join(element.itertext()).split())
        if text:
            paragraphs.append(text)
        return
    own = " ".join((element.text or "").split())
    if own:
        paragraphs.append(own)
    for child in element:
        _collect(child, paragraphs)


def parse_section(element: ET.Element, default_rulebook: str = "") -> ParsedSection:
    number = element.get("N", "")
    head = element.find("HEAD")
    heading = " ".join("".join(head.itertext()).split()) if head is not None else ""
    paragraphs: list[str] = []
    for child in element:
        _collect(child, paragraphs)
    # Some agencies' sections carry no short name ("FAR", "VAAR"): label them OTHER
    # and cite them in full, so they can still be found and cited
    citation, rulebook = f"48 CFR {number}", default_rulebook or "OTHER"
    try:
        short = json.loads(element.get("hierarchy_metadata", "{}")).get("alternate_reference")
    except ValueError:
        short = None
    if short and " " in short:
        citation, rulebook = short, short.split()[0]
    return ParsedSection(number, rulebook, citation, heading, "\n".join(paragraphs))


def sections_in_part(xml: str) -> list[ParsedSection]:
    """Every real section of a part (appendices and reserved sections are skipped)."""
    root = ET.fromstring(xml.strip())
    sections = [parse_section(e) for e in root.iter("DIV8") if e.get("TYPE") == "SECTION"]
    return [s for s in sections if s.text and "[Reserved]" not in s.heading]


def chunk_text(text: str, limit: int) -> list[str]:
    """Split on paragraph boundaries into pieces of about `limit` characters."""
    chunks, current = [], ""
    for paragraph in text.split("\n"):
        if current and len(current) + len(paragraph) + 1 > limit:
            chunks.append(current)
            current = ""
        # A single huge paragraph is cut, so no chunk is unbounded
        while len(paragraph) > limit * 2:
            chunks.append(paragraph[:limit])
            paragraph = paragraph[limit:]
        current = f"{current}\n{paragraph}" if current else paragraph
    if current:
        chunks.append(current)
    return chunks
