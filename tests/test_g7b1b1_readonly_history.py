from __future__ import annotations

import pytest

from intent_resolution_runtime import (
    AdmittedHistoryRepository,
    HistoryIntegrityError,
    HistoryPage,
    HistoryQuery,
    HistoryReader,
    HistoryReadLimitError,
    HistoryRecord,
    InMemoryAdmittedHistoryRepository,
    RecordIdentity,
    ValidationError,
    read_history_records,
)


def record(label: str, schema: str = "irr.test.v1") -> HistoryRecord:
    return HistoryRecord.from_canonical_bytes(
        ('{"schema":"' + schema + '","value":"' + label + '"}').encode()
    )


RECORDS = tuple(sorted((record("a"), record("b"), record("c")), key=lambda r: str(r.identity)))
A, B, C = RECORDS


class Reader:
    def __init__(self, *pages: HistoryPage) -> None:
        self.pages = iter(pages)
        self.queries: list[HistoryQuery] = []

    def get(self, identity: RecordIdentity) -> HistoryRecord | None:
        raise AssertionError("traversal does not need get")

    def read(self, query: HistoryQuery) -> HistoryPage:
        self.queries.append(query)
        return next(self.pages)


def scan(reader: HistoryReader, query: HistoryQuery = HistoryQuery(2)):
    return read_history_records(reader, query, max_pages=5, max_records=10)


def test_read_only_protocol_and_empty_result() -> None:
    reader = Reader(HistoryPage((), None))
    assert isinstance(reader, HistoryReader)
    assert not isinstance(reader, AdmittedHistoryRepository)
    assert not hasattr(reader, "persist")
    assert scan(reader) == ()
    assert reader.queries == [HistoryQuery(2)]


def test_reference_repository_and_exact_bytes() -> None:
    repo = InMemoryAdmittedHistoryRepository()
    for entry in reversed(RECORDS):
        repo.persist(entry)
    before = repo.read(HistoryQuery(10))
    assert isinstance(repo, HistoryReader)
    assert isinstance(repo, AdmittedHistoryRepository)
    actual = scan(repo)
    assert actual == RECORDS
    assert all(x.canonical_record_bytes == y.canonical_record_bytes for x, y in zip(actual, RECORDS))
    assert repo.read(HistoryQuery(10)) == before


def test_single_page_and_exact_budget() -> None:
    reader = Reader(HistoryPage((A, B), None))
    assert read_history_records(reader, HistoryQuery(2), max_pages=1, max_records=2) == (A, B)
    assert len(reader.queries) == 1


def test_short_intermediate_page_and_cursor() -> None:
    reader = Reader(HistoryPage((A,), A.identity), HistoryPage((B, C), None))
    assert scan(reader) == RECORDS
    assert reader.queries == [HistoryQuery(2), HistoryQuery(2, after_identity=A.identity)]


def test_initial_cursor_and_type_filter() -> None:
    repo = InMemoryAdmittedHistoryRepository()
    other = record("other", "irr.other.v1")
    for entry in (*RECORDS, other):
        repo.persist(entry)
    assert scan(repo, HistoryQuery(1, "irr.test.v1", A.identity)) == (B, C)


@pytest.mark.parametrize("pages", [
    (HistoryPage((A, B, C), None),),
    (HistoryPage((B, A), None),),
    (HistoryPage((A,), B.identity),),
    (HistoryPage((A,), A.identity), HistoryPage((A,), None)),
    (HistoryPage((B,), B.identity), HistoryPage((A,), None)),
    (HistoryPage((A,), A.identity), HistoryPage((B,), A.identity)),
    (HistoryPage((), A.identity),),
    (HistoryPage((A,), A.identity), HistoryPage((), None)),
])
def test_malformed_pagination_fails_closed(pages: tuple[HistoryPage, ...]) -> None:
    with pytest.raises(HistoryIntegrityError):
        scan(Reader(*pages))


def test_duplicates_within_page_rejected_by_existing_contract() -> None:
    with pytest.raises(ValidationError):
        HistoryPage((A, A), None)


def test_wrong_type_and_initial_cursor_rejected() -> None:
    with pytest.raises(HistoryIntegrityError, match="record type"):
        scan(Reader(HistoryPage((A,), None)), HistoryQuery(2, "irr.other.v1"))
    with pytest.raises(HistoryIntegrityError, match="strictly advance"):
        scan(Reader(HistoryPage((A,), None)), HistoryQuery(2, after_identity=A.identity))


def test_wrong_page_object_rejected() -> None:
    class BadReader(Reader):
        def read(self, query: HistoryQuery) -> HistoryPage:
            return None  # type: ignore[return-value]

    with pytest.raises(HistoryIntegrityError, match="HistoryPage"):
        scan(BadReader())


def test_page_budget_failure_does_not_request_extra_page() -> None:
    reader = Reader(HistoryPage((A,), A.identity))
    with pytest.raises(HistoryReadLimitError, match="page limit"):
        read_history_records(reader, HistoryQuery(2), max_pages=1, max_records=10)
    assert len(reader.queries) == 1


def test_record_budget_shrinks_page_and_fails_if_more() -> None:
    reader = Reader(HistoryPage((A, B), B.identity), HistoryPage((C,), C.identity))
    with pytest.raises(HistoryReadLimitError, match="record limit"):
        read_history_records(reader, HistoryQuery(2), max_pages=5, max_records=3)
    assert [query.limit for query in reader.queries] == [2, 1]


@pytest.mark.parametrize("pages,records", [(0, 1), (1, 0), (True, 1), (1, True), (-1, 1)])
def test_invalid_limits_fail_before_read(pages: int, records: int) -> None:
    reader = Reader()
    with pytest.raises(ValidationError):
        read_history_records(reader, HistoryQuery(2), max_pages=pages, max_records=records)
    assert reader.queries == []


def test_reader_failure_is_not_empty_history_or_retried() -> None:
    failure = OSError("source unavailable")

    class FailingReader(Reader):
        def read(self, query: HistoryQuery) -> HistoryPage:
            self.queries.append(query)
            if len(self.queries) == 1:
                return HistoryPage((A,), A.identity)
            raise failure

    reader = FailingReader()
    with pytest.raises(OSError) as error:
        scan(reader)
    assert error.value is failure
    assert len(reader.queries) == 2
