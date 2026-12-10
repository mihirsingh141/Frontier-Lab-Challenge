"""Guess what kind of document a file is from its name. Plain rules, easy to inspect."""

import re

# First match wins, so order matters: "Revised RFIs ... 0002.pdf" is Q&A, not an amendment
RULES = [
    ("qa", r"question|\brfi|response \d+|q&a|q and a"),
    # VA names amendments like "36C77622B0026 0003.pdf": the solicitation number plus 000n
    ("amendment", r"amend|36c\w+\s+000\d"),
    ("wage_rates", r"wage|davis"),
    ("site_visit", r"site visit"),
    ("drawing", r"drawing|\bplans?\b|layout|sheet|\bdwg|[A-Z]{1,3}-?\d{3}[A-Z]?\.pdf"),
    ("specification", r"specification|\bspecs?\b|\bsow\b|statement of work|scope|performance work"),
    ("solicitation", r"solicitation|\brfp\b|\bifb\b|\bsf ?1442|\bsf ?1449"),
    ("form", r"form|attachment|certif|representation|safety|protocol|hours|subcontracting|justification"),
]
COMPILED = [(name, re.compile(pattern, re.IGNORECASE)) for name, pattern in RULES]


def classify_document(file_name: str) -> str:
    for name, pattern in COMPILED:
        if pattern.search(file_name):
            return name
    return "other"
