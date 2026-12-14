import sys
from pathlib import Path

# Sicherstellen, dass das src-Verzeichnis im sys.path ist (für Imports ohne Installation)
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from fiddk_validator.validator import summarize_results, validate  # noqa: E402


def test_valid_minimal_conforms():
    data_path = ROOT / "tests" / "data" / "edm" / "valid" / "minimal.ttl"
    conforms, _, report = validate(data_path=data_path, inference="none", debug=False)
    assert conforms is True, f"SHACL-Report:\n{report}"


def test_valid_rich_conforms():
    data_path = ROOT / "tests" / "data" / "edm" / "valid" / "rich.ttl"
    conforms, _, report = validate(data_path=data_path, inference="none", debug=False)
    assert conforms is True, f"SHACL-Report:\n{report}"


def test_invalid_missing_required_not_conform():
    data_path = ROOT / "tests" / "data" / "edm" / "invalid" / "missing_required.ttl"
    conforms, _, report = validate(data_path=data_path, inference="none", debug=False)
    assert conforms is False, f"Erwartet: nicht konform. SHACL-Report:\n{report}"


def test_multiple_isbn_issn_part_number_and_shelf_mark_conform(tmp_path: Path):
    data = """
    @prefix dc: <http://purl.org/dc/elements/1.1/> .
    @prefix edm: <http://www.europeana.eu/schemas/edm/> .
    @prefix bibo: <http://purl.org/ontology/bibo/> .
    @prefix bf: <http://id.loc.gov/ontologies/bibframe/> .

    <http://performing-arts.eu/Record/TST_MULTI_IDS>
        a edm:ProvidedCHO ;
        dc:title "Mehrbändiges Werk"@de ;
        dc:type "Buch" ;
        dc:language "de" ;
        edm:type "TEXT" ;
        bibo:isbn "978-3-89500-123-4" ;
        bibo:isbn "3-89500-123-6" ;
        bibo:issn "1234-5678" ;
        bibo:issn "2345-678X" ;
        bf:partNumber "Bd. 1" ;
        bf:partNumber "Bd. 2" ;
        bf:shelfMark "Signatur A 1" ;
        bf:shelfMark "Signatur B 2" .
    """
    data_path = tmp_path / "multi_ids.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, _, report = validate(data_path=data_path, inference="none")
    assert conforms is True, f"SHACL-Report:\n{report}"


def test_invalid_second_isbn_still_fails(tmp_path: Path):
    data = """
    @prefix dc: <http://purl.org/dc/elements/1.1/> .
    @prefix edm: <http://www.europeana.eu/schemas/edm/> .
    @prefix bibo: <http://purl.org/ontology/bibo/> .

    <http://performing-arts.eu/Record/TST_BAD_SECOND_ISBN>
        a edm:ProvidedCHO ;
        dc:title "Buch mit fehlerhafter Zweit-ISBN"@de ;
        dc:type "Buch" ;
        dc:language "de" ;
        edm:type "TEXT" ;
        bibo:isbn "978-3-89500-123-4" ;
        bibo:isbn "UNGUELTIG" .
    """
    data_path = tmp_path / "bad_second_isbn.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, _, report = validate(data_path=data_path, inference="none")
    assert conforms is False, f"Erwartet: nicht konform. SHACL-Report:\n{report}"


def test_analog_aggregation_and_text_without_language_emit_warnings_only(tmp_path: Path):
    data = """
    @prefix dc: <http://purl.org/dc/elements/1.1/> .
    @prefix edm: <http://www.europeana.eu/schemas/edm/> .
    @prefix ore: <http://www.openarchives.org/ore/terms/> .

    <http://performing-arts.eu/Record/TST_ANALOG_TEXT>
        a edm:ProvidedCHO ;
        dc:title "Analoger Text ohne Sprachangabe"@de ;
        dc:type "Programmheft" ;
        edm:type "TEXT" .

    <http://performing-arts.eu/aggregation/TST_ANALOG_TEXT>
        a ore:Aggregation ;
        edm:aggregatedCHO <http://performing-arts.eu/Record/TST_ANALOG_TEXT> ;
        edm:dataProvider "Beispiel-Archiv"@de ;
        edm:provider "FID Darstellende Kunst"@de .
    """
    data_path = tmp_path / "analog_text_warnings.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, results_graph, report = validate(data_path=data_path, inference="none")
    assert conforms is True, f"Warnungen dürfen standardmäßig nicht blockieren.\n{report}"

    summary = summarize_results(results_graph)
    assert summary.total_results == 2
    assert all(
        group.severity == "http://www.w3.org/ns/shacl#Warning" for group in summary.groups
    )
    source_shapes = {group.source_shape for group in summary.groups}
    assert source_shapes == {
        "https://performing-arts.eu/shapes/fiddk/AggregationShownAtOrByShape",
        "https://performing-arts.eu/shapes/fiddk/ProvidedCHOTextLanguageShape",
    }

    strict_conforms, _, _ = validate(
        data_path=data_path,
        inference="none",
        allow_warnings=False,
    )
    assert strict_conforms is False
