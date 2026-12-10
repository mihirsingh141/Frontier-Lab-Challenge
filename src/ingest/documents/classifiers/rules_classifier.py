import re

from src.ingest.documents.classifiers.base import Classification, DocumentClassifier, FileSample, register_classifier

# File-name rules. First match wins, so order matters: "Revised RFIs ... 0002.pdf" is Q&A, not an amendment
RULES = [
    ("qa", r"question|\brfi|response \d+|q&a|q and a"),
    # VA names amendments like "36C77622B0026 0003.pdf": the solicitation number plus 000n
    ("amendment", r"amend|36c\w+\s+000\d"),
    ("wage_rates", r"wage|davis"),
    # Before drawings: a "Site Visit Sign-In Sheet" is not a drawing sheet
    ("form", r"site visit|sign-in"),
    ("drawing", r"drawing|\bplans?\b|layout|sheet|\bdwg|[A-Z]{1,3}-?\d{3}[A-Z]?\.pdf"),
    ("specification", r"specification|\bspecs?\b|\bsow\b|statement of work|scope|performance work"),
    ("solicitation", r"solicitation|\brfp\b|\bifb\b|\bsf ?1442|\bsf ?1449"),
    ("form", r"form|attachment|certif|representation|safety|protocol|hours|subcontracting|justification"),
]
COMPILED = [(name, re.compile(pattern, re.IGNORECASE)) for name, pattern in RULES]


@register_classifier("rules")
class RuleClassifier(DocumentClassifier):
    """Guesses from the file name only. Free and predictable; misses files with unusual names.
    Used on its own, or as the last resort when the model cannot answer."""

    def classify(self, sample: FileSample) -> Classification:
        for name, pattern in COMPILED:
            if pattern.search(sample.name):
                return Classification(name, "rules")
        return Classification("other", "rules")
