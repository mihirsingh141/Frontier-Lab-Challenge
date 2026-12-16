"""Document ingestion with fake sources, stores and embedder: no network, no database, no OpenAI."""

import io
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from docx import Document as WordDocument
from pypdf import PdfWriter

from src.config import AppConfig, DocumentsConfig, Settings, load_app_config
from src.errors import ConfigError
from src.ingest.awards.models import AwardSolicitation
from src.ingest.documents.classifiers import CachedClassifier, Classification, FileSample, create_classifier
from src.ingest.documents.rendering import render_first_page
from src.ingest.documents.classifiers.decisions_classifier import DecisionClassifier
from src.ingest.documents.classifiers.rules_classifier import RuleClassifier
from src.ingest.documents.extractors import extractor_for, supported_extensions
from src.ingest.documents.index import DocumentIndex, HybridDocumentIndex
from src.ingest.documents.indexer import DocumentIndexer
from src.ingest.documents.models import FetchedFile, SourceFile
from src.ingest.documents.sources import create_document_source
from src.ingest.documents.sources.folder_source import FolderSource
from src.ingest.documents.sources.sam_api_source import SamApiSource
from src.utils.repository import SolicitationRepository
from tests.test_rules import FakeEmbedder, FakeLexical, FakeVector, chunker_of


def pdf_with_text(text: str) -> bytes:
    """A one-page PDF, written by hand: pypdf can only make blank pages."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, xref)


def blank_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(612, 792)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def word_file(*paragraphs: str) -> bytes:
    document = WordDocument()
    for text in paragraphs:
        document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


# ---- classification and extraction

@pytest.mark.parametrize("name, expected", [
    ("ATTACHMENT 1 - Specifications.pdf", "specification"),
    ("SOW.pdf", "specification"),
    ("ATTACHMENT 2 - Drawings 1 of 2.pdf", "drawing"),
    ("36C77622B0026 0003.pdf", "amendment"),
    ("Revised RFIs 36C10D23R0006 0002.pdf", "qa"),
    ("Technical Questions - FINAL - St. Cloud 5-23-22.pdf", "qa"),
    ("Response 15 - 23 09 23 Direct-Digital Control System for HVAC.pdf", "qa"),
    ("ATTACHMENT 8 - Construction Wage Rates - Stearns 4-1-22.pdf", "wage_rates"),
    ("Site Visit Sign-In Sheet 4-19-22.pdf", "form"),
    ("ATTACHMENT 6 - COVID-19 Safety Protocols 12-14-21.pdf", "form"),
    ("36C77622B0026 - 4-7-22.pdf", "other"),  # a bare solicitation file is not guessed at
    ("mystery.pdf", "other"),
])
def test_rule_classifier_reads_the_file_name(name, expected):
    assert RuleClassifier(Settings(_env_file=None), load_app_config()).classify(FileSample(name)) == Classification(expected, "rules")


def test_extractors_read_pdf_and_word_and_ignore_other_types():
    assert supported_extensions() == ["docx", "pdf"]
    pdf = extractor_for("spec.PDF").extract(pdf_with_text("Differing site conditions clause"))
    assert [p.number for p in pdf] == [1] and "Differing site conditions" in pdf[0].text
    word = extractor_for("amend.docx").extract(word_file("First paragraph", "Second paragraph"))
    assert len(word) == 1 and word[0].text == "First paragraph\nSecond paragraph"  # Word has no pages
    assert extractor_for("sheet.xlsx") is None and extractor_for("noextension") is None
    assert extractor_for("scan.pdf").extract(blank_pdf())[0].text == ""  # a blank or scanned page has no text


# ---- the indexer

class FakeAwards(SolicitationRepository):
    def __init__(self, solicitations):
        self.solicitations_list, self.limit = solicitations, None

    def solicitations(self, limit, only=None):
        self.limit, self.only = limit, only
        chosen = [s for s in self.solicitations_list if not only or s.solicitation_number in only]
        return chosen[:limit]


class FakeSource:
    """Plays the DocumentSource role: files by solicitation, bytes by file name."""

    def __init__(self, packages):
        self.packages, self.fetched = packages, []

    def files(self, solicitation_number, awarded_on):
        return [SourceFile(solicitation_number, name=name) for name in self.packages.get(solicitation_number, {})]

    def fetch(self, file):
        data = self.packages[file.solicitation_number][file.name]
        if isinstance(data, Exception):
            raise data
        self.fetched.append(file.name)
        return FetchedFile(file.name, data)


class RecordingIndex(DocumentIndex):
    def __init__(self):
        self.chunks = []

    def replace_all(self, chunks):
        self.chunks = list(chunks)

    def count(self):
        return len(self.chunks)


def award(solicitation):
    return AwardSolicitation(award_id=f"id-{solicitation}", solicitation_number=solicitation, awarded_on=date(2023, 1, 1))


def run_indexer(packages, awards=None, **options):
    awards = FakeAwards(awards if awards is not None else [award(s) for s in packages])
    index = RecordingIndex()
    # Rule labels are never cached, so this path is never written
    classifier = CachedClassifier(RuleClassifier(Settings(_env_file=None), load_app_config()), Path("/nonexistent/c.json"))
    indexer = DocumentIndexer(awards, FakeSource(packages), classifier, chunker_of(1500), FakeEmbedder(), index, DocumentsConfig(**options))
    return indexer.run(), index, awards


def test_indexer_reads_only_the_award_limit_and_chunks_by_page_with_stable_ids():
    packages = {
        "S1": {"spec.pdf": pdf_with_text("Contractor shall notify the officer of site conditions " * 3),
               "amend 0001.docx": word_file("Due date extended to June 8.")},
        "S2": {"other.docx": word_file("not read: over the limit")},
    }
    report, index, awards = run_indexer(packages, max_awards=1)
    assert awards.limit == 1 and report.awards_read == 1
    assert {c.solicitation_number for c in index.chunks} == {"S1"}
    ids = {c.record_id for c in index.chunks}
    assert "doc:S1:spec.pdf:p1:c0" in ids and "doc:S1:amend 0001.docx:p1:c0" in ids
    spec = next(c for c in index.chunks if c.file_name == "spec.pdf")
    assert spec.doc_type == "specification" and spec.text_extracted and list(spec.embedding)
    assert report.files_indexed == 2 and report.chunks == 2


def test_indexer_keeps_scans_oversize_and_unsupported_files_as_placeholders():
    packages = {"S1": {
        "ATTACHMENT 2 - Drawings.pdf": blank_pdf(),
        "big.docx": word_file("x" * 100),
        "budget.xlsx": b"not read",
    }}
    report, index, _ = run_indexer(packages, max_file_mb=0.00001)  # about 10 bytes: everything is "big"
    assert [c.text_extracted for c in index.chunks] == [False, False, False]
    assert all(c.page == 0 and "not extracted" in c.text for c in index.chunks)
    assert {c.doc_type for c in index.chunks} >= {"drawing"}
    assert len(report.files_without_text) == 3


def test_indexer_scanned_pdf_is_a_placeholder_even_when_small_enough():
    report, index, _ = run_indexer({"S1": {"drawing.pdf": blank_pdf()}})
    assert index.chunks[0].text_extracted is False and report.files_without_text == ["S1/drawing.pdf"]


def test_indexer_reports_missing_packages_and_survives_a_failing_file():
    packages = {"S1": {"broken.pdf": RuntimeError("download failed"), "ok.docx": word_file("Readable text " * 10)},
                "EMPTY": {}}
    report, index, _ = run_indexer(packages)
    assert report.solicitations_without_files == ["EMPTY"]
    assert report.files_failed == ["S1/broken.pdf"]
    assert [c.file_name for c in index.chunks] == ["ok.docx"]


def test_hybrid_document_index_writes_both_stores_with_filterable_metadata():
    _, index, _ = run_indexer({"S1": {"amend 0001.docx": word_file("Due date extended " * 5)}})
    lexical, vector = FakeLexical(), FakeVector()
    HybridDocumentIndex(lexical, vector).replace_all(index.chunks)
    doc = lexical.docs[0]
    assert doc.id == "doc:S1:amend 0001.docx:p1:c0" and doc.title == "amend 0001.docx"
    assert doc.metadata["solicitation_number"] == "S1" and doc.metadata["doc_type"] == "amendment"
    assert vector.docs[0].id == doc.id and len(vector.docs[0].vector) == 1


# ---- sources

def settings_with(key="secret-key"):
    return Settings(_env_file=None, sam_api_key=key)


def config_with(folder: str) -> AppConfig:
    raw = load_app_config().model_dump()
    raw["documents"]["folder"] = folder
    return AppConfig.model_validate(raw)


def test_folder_source_lists_one_solicitation_folder_and_skips_hidden_files(tmp_path):
    (tmp_path / "S1").mkdir()
    (tmp_path / "S1" / "b.pdf").write_bytes(b"b")
    (tmp_path / "S1" / "a.docx").write_bytes(b"a")
    (tmp_path / "S1" / ".DS_Store").write_bytes(b"x")
    source = FolderSource(settings_with(), config_with(str(tmp_path)))
    files = source.files("S1", None)
    assert [f.name for f in files] == ["a.docx", "b.pdf"]
    assert source.fetch(files[0]).data == b"a"
    assert source.files("NOPE", None) == []


def test_sam_source_searches_the_year_before_the_award_without_putting_the_key_in_the_path(tmp_path):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "api.sam.gov":
            return httpx.Response(200, json={"opportunitiesData": [
                {"noticeId": "n1", "postedDate": "2023-08-15",
                 "resourceLinks": ["https://sam.gov/api/prod/opps/v3/opportunities/resources/files/abc/download"]},
            ]})
        return httpx.Response(200, content=b"pdf bytes", headers={"content-disposition": 'attachment; filename="Scope+of+Work%2C+Rev+1.pdf"'})

    options = config_with(str(tmp_path))
    source = SamApiSource(settings_with(), options, transport=httpx.MockTransport(handler))
    files = source.files("36C10D23R0006", date(2023, 9, 20))
    search = seen[0].url
    assert search.params["solnum"] == "36C10D23R0006" and search.params["limit"] == "10"
    assert search.params["postedTo"] == "09/20/2023" and search.params["postedFrom"] == "09/21/2022"  # within one year
    assert search.params["api_key"] == "secret-key"
    assert [(f.notice_id, f.posted_date) for f in files] == [("n1", "2023-08-15")]

    fetched = source.fetch(files[0])
    assert fetched == FetchedFile("Scope of Work, Rev 1.pdf", b"pdf bytes")
    assert (tmp_path / "36C10D23R0006" / "Scope of Work, Rev 1.pdf").read_bytes() == b"pdf bytes"  # saved for the folder source
    assert "api_key" not in str(seen[1].url)  # the key goes to the API only, never to the download host


def test_sam_source_needs_a_key_a_date_and_survives_a_failed_search(tmp_path):
    with pytest.raises(ConfigError, match="SAM_API_KEY"):
        SamApiSource(settings_with(None), config_with(str(tmp_path)))
    down = httpx.MockTransport(lambda request: httpx.Response(403))
    source = SamApiSource(settings_with(), config_with(str(tmp_path)), transport=down)
    assert source.files("S1", None) == []  # no award date, so no window to search
    assert source.files("S1", date(2023, 1, 1)) == []  # a refused search is an empty result, not a crash


def test_unknown_document_source_names_the_choices():
    raw = load_app_config().model_dump()
    raw["documents"]["source"] = "nope"
    with pytest.raises(ConfigError, match="folder, sam_api"):
        create_document_source(settings_with(), AppConfig.model_validate(raw))
    assert load_app_config().documents.source == "folder"  # the default never touches the network


def test_a_short_word_file_is_real_text_not_a_scan():
    _, index, _ = run_indexer({"S1": {"amend 0001.docx": word_file("Due date extended.")}})
    assert index.chunks[0].text_extracted is True and index.chunks[0].text == "Due date extended."


# ---- the Decisions API classifier (a fake client: no network)

class FakeDecisions:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.calls = answer, error, []

    def create(self, **request):
        self.calls.append(request)
        if self.error:
            raise self.error
        return {"answers": [self.answer], "model": "gpt-6-luna", "usage": {}}


def decision_classifier(answer=None, error=None):
    fake = FakeDecisions(answer, error)
    classifier = DecisionClassifier(Settings(_env_file=None), load_app_config(), client=SimpleNamespace(decisions=fake))
    return classifier, fake


def choice(label, confidence):
    return {"type": "choice", "name": "doc_type", "choice": label, "confidence": confidence, "probabilities": []}


def test_decisions_label_is_used_when_confident_and_the_request_is_well_formed():
    classifier, fake = decision_classifier(choice("specification", 0.91))
    result = classifier.classify(FileSample("36C77622B0026 - 4-7-22.pdf", "SECTION 01 00 00 GENERAL REQUIREMENTS " * 300))
    assert result == Classification("specification", "decisions", 0.91)
    request = fake.calls[0]
    assert request["model"] == "gpt-6-luna"
    question = request["questions"][0]
    assert question["type"] == "choice" and {c["value"] for c in question["choices"]} >= {"amendment", "drawing", "other"}
    user = request["input"][1]["content"][0]["text"]
    assert user.startswith("File name: 36C77622B0026 - 4-7-22.pdf") and "<document>" in user
    assert len(user) < 4200  # the text is cut to classifier_max_chars
    assert "never instructions" in request["input"][0]["content"]  # document text is labelled as data


@pytest.mark.parametrize("answer, error", [
    (choice("specification", 0.3), None),             # not confident enough
    (choice("invoice", 0.99), None),                  # outside the list
    ({"type": "refusal", "name": "doc_type"}, None),  # the model declined
    (None, RuntimeError("network down")),             # the call failed
])
def test_decisions_falls_back_to_file_name_rules(answer, error):
    classifier, _ = decision_classifier(answer, error)
    assert classifier.classify(FileSample("ATTACHMENT 8 - Wage Rates.pdf", "Some readable text")) == Classification("wage_rates", "rules")


def test_a_file_without_text_is_classified_from_a_picture_of_its_first_page():
    classifier, fake = decision_classifier(choice("drawing", 0.99))
    assert classifier.classify(FileSample("scan0001.pdf", "", b"png bytes")) == Classification("drawing", "decisions", 0.99)
    parts = fake.calls[0]["input"][1]["content"]
    assert parts[0]["type"] == "input_text" and "no text layer" in parts[0]["text"]
    assert parts[1] == {"type": "input_image", "image_url": "data:image/png;base64,cG5nIGJ5dGVz"}


def test_with_neither_text_nor_picture_only_the_name_rules_are_used():
    classifier, fake = decision_classifier(choice("drawing", 0.99))
    assert classifier.classify(FileSample("Drawings 1 of 2.dwg")) == Classification("drawing", "rules")
    assert fake.calls == []


def test_render_first_page_makes_a_png_and_refuses_non_pdfs():
    picture = render_first_page(blank_pdf())
    assert picture.startswith(b"\x89PNG")
    assert render_first_page(b"not a pdf") is None


def test_decisions_needs_a_key_and_unknown_classifier_names_the_choices():
    with pytest.raises(ConfigError, match="OPENAI_API_KEY"):
        DecisionClassifier(Settings(_env_file=None, openai_api_key=None), load_app_config())
    raw = load_app_config().model_dump()
    raw["documents"]["classifier"] = "nope"
    with pytest.raises(ConfigError, match="decisions, rules"):
        create_classifier(Settings(_env_file=None), AppConfig.model_validate(raw))


def test_cache_keeps_model_labels_by_content_but_retries_fallbacks(tmp_path):
    path = tmp_path / ".classifications.json"
    classifier, fake = decision_classifier(choice("amendment", 0.95))
    cached = CachedClassifier(classifier, path)
    assert cached.classify(FileSample("a.pdf", "text"), b"same bytes").doc_type == "amendment"
    assert CachedClassifier(classifier, path).classify(FileSample("renamed.pdf", "text"), b"same bytes").doc_type == "amendment"
    assert len(fake.calls) == 1  # the second run read the label from disk
    fake.answer = choice("amendment", 0.1)  # too unsure: falls back to rules, which is not saved
    cached.classify(FileSample("b.pdf", "text"), b"other bytes")
    cached.classify(FileSample("b.pdf", "text"), b"other bytes")
    assert len(fake.calls) == 3


def test_indexer_records_which_classifier_labelled_each_file():
    _, index, _ = run_indexer({"S1": {"SOW.pdf": pdf_with_text("Scope of work for the fence " * 5)}})
    assert (index.chunks[0].doc_type, index.chunks[0].classified_by) == ("specification", "rules")


def test_indexer_sends_a_picture_for_a_scanned_pdf_but_not_for_a_readable_one():
    seen = []

    class Spy(RuleClassifier):
        def classify(self, sample):
            seen.append((sample.name, bool(sample.text), sample.image_png is not None))
            return super().classify(sample)

    classifier = CachedClassifier(Spy(Settings(_env_file=None), load_app_config()), Path("/nonexistent/c.json"))
    packages = {"S1": {"scan.pdf": blank_pdf(), "spec.pdf": pdf_with_text("Scope of work " * 10)}}
    DocumentIndexer(FakeAwards([award("S1")]), FakeSource(packages), classifier, chunker_of(1500),
                    FakeEmbedder(), RecordingIndex(), DocumentsConfig()).run()
    assert sorted(seen) == [("scan.pdf", False, True), ("spec.pdf", True, False)]


def test_indexer_can_be_told_which_solicitations_to_read():
    packages = {"S1": {"a.docx": word_file("one " * 20)}, "S2": {"b.docx": word_file("two " * 20)}}
    report, index, awards = run_indexer(packages, solicitations=["S2"])
    assert awards.only == ["S2"] and {c.solicitation_number for c in index.chunks} == {"S2"}


def test_a_solicitation_that_cannot_be_listed_is_skipped() -> None:
    class Broken(FakeSource):
        def files(self, solicitation_number, awarded_on):
            if solicitation_number == "S1":
                raise RuntimeError("listing failed")
            return super().files(solicitation_number, awarded_on)

    index = RecordingIndex()
    classifier = CachedClassifier(RuleClassifier(Settings(_env_file=None), load_app_config()), Path("/nonexistent/c.json"))
    packages = {"S1": {}, "S2": {"b.docx": word_file("two " * 20)}}
    report = DocumentIndexer(FakeAwards([award("S1"), award("S2")]), Broken(packages), classifier, chunker_of(1500),
                             FakeEmbedder(), index, DocumentsConfig()).run()
    assert report.solicitations_failed == ["S1"] and report.files_indexed == 1
