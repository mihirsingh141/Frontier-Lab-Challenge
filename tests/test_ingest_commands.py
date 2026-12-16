"""The rules and documents commands: exit codes and summaries, with fake indexers."""

from src.ingest.documents.build_documents import main as index_documents
import pytest

from src.errors import NothingToIndex
from src.ingest.documents.indexer import DocumentReport
from src.ingest.rules.build_rules import main as index_rules
from src.ingest.rules.indexer import RuleReport
from src.utils.http.json_client import ApiError
from src.utils.store import opensearch_support


class FakeIndexer:
    def __init__(self, result=None, error: BaseException | None = None) -> None:
        self.result, self.error = result, error

    def run(self):
        if self.error:
            raise self.error
        return self.result


def test_a_finished_build_prints_its_summary_and_exits_0(capsys) -> None:
    assert index_rules([], FakeIndexer(RuleReport(chunks=42, parts_skipped=["99"]))) == 0
    out = capsys.readouterr().out
    assert "Indexed 42 chunks." in out and "Parts skipped (1): 99" in out

    report = DocumentReport(awards_read=1, files_indexed=2, chunks=9, files_failed=["S/a.pdf"])
    assert index_documents([], FakeIndexer(report)) == 0
    out = capsys.readouterr().out
    assert "indexed 2 files, 9 chunks" in out and "S/a.pdf" in out


def test_an_unreachable_api_exits_1_and_ctrl_c_exits_130() -> None:
    assert index_rules([], FakeIndexer(error=ApiError("eCFR is down"))) == 1
    assert index_documents([], FakeIndexer(error=KeyboardInterrupt())) == 130
    assert index_rules([], FakeIndexer(error=NothingToIndex("kept"))) == 1


def test_an_empty_rebuild_keeps_the_current_index(monkeypatch) -> None:
    deleted, switched = [], []

    class Indices:
        def create(self, index, body): ...
        def delete(self, index):
            deleted.append(index)
        def update_aliases(self, body):
            switched.append(body)

    client = type("Client", (), {"indices": Indices()})()
    monkeypatch.setattr(opensearch_support.helpers, "bulk", lambda *a, **k: (0, []))
    with pytest.raises(NothingToIndex):
        opensearch_support.replace_index(client, "rules", {}, [])
    assert len(deleted) == 1 and not switched
