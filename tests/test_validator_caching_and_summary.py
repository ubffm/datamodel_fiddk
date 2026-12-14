import json
import os
from pathlib import Path

import pytest
from rdflib import Graph
from rdflib.plugin import PluginException

from fiddk_validator import (
    ValidationSummary,
    summarize_results,
    validate,
    validate_to_files,
)
from fiddk_validator.cli import main as cli_main
from fiddk_validator.validator import _load_default_shapes_graph, _load_path_shapes_graph

ROOT = Path(__file__).resolve().parents[1]


def test_default_shapes_graph_is_cached_and_not_mutated() -> None:
    _load_default_shapes_graph.cache_clear()
    minimal_path = ROOT / "tests" / "data" / "edm" / "valid" / "minimal.ttl"

    conforms_1, _, _ = validate(data_path=minimal_path, inference="none")
    assert conforms_1 is True
    cached_graph = _load_default_shapes_graph()
    triple_count_after_first = len(cached_graph)

    conforms_2, _, _ = validate(data_path=minimal_path, inference="none")
    assert conforms_2 is True

    info = _load_default_shapes_graph.cache_info()
    assert info.misses == 1
    assert info.hits >= 1
    assert len(cached_graph) == triple_count_after_first


def test_path_shapes_graph_is_cached_and_respects_mtime(tmp_path: Path) -> None:
    _load_path_shapes_graph.cache_clear()
    shapes_dir = ROOT / "src" / "fiddk_validator" / "shapes"
    minimal_path = ROOT / "tests" / "data" / "edm" / "valid" / "minimal.ttl"

    validate(data_path=minimal_path, shacl_path=shapes_dir, inference="none")
    validate(data_path=minimal_path, shacl_path=shapes_dir, inference="none")

    info = _load_path_shapes_graph.cache_info()
    assert info.misses == 1
    assert info.hits >= 1

    custom_shape = tmp_path / "custom.ttl"
    custom_shape.write_text(
        """
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        @prefix edm: <http://www.europeana.eu/schemas/edm/> .
        @prefix dc: <http://purl.org/dc/elements/1.1/> .

        <http://example.org/S> a sh:NodeShape ;
            sh:targetClass edm:ProvidedCHO ;
            sh:property [ sh:path dc:title ; sh:minCount 1 ] .
        """,
        encoding="utf-8",
    )
    conforms_ok, _, _ = validate(data_path=minimal_path, shacl_path=custom_shape, inference="none")
    assert conforms_ok is True

    # Shape so ändern, dass sie für minimal.ttl fehlschlägt (neues mtime -> kein veralteter Cache)
    prev_mtime_ns = custom_shape.stat().st_mtime_ns
    custom_shape.write_text(
        """
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        @prefix edm: <http://www.europeana.eu/schemas/edm/> .
        @prefix dc: <http://purl.org/dc/elements/1.1/> .

        <http://example.org/S> a sh:NodeShape ;
            sh:targetClass edm:ProvidedCHO ;
            sh:property [ sh:path dc:coverage ; sh:minCount 1 ] .
        """,
        encoding="utf-8",
    )
    os.utime(custom_shape, ns=(prev_mtime_ns + 1_000_000_000, prev_mtime_ns + 1_000_000_000))
    conforms_fail, _, _ = validate(
        data_path=minimal_path,
        shacl_path=custom_shape,
        inference="none",
    )
    assert conforms_fail is False


def test_summarize_results_conforming() -> None:
    minimal_path = ROOT / "tests" / "data" / "edm" / "valid" / "minimal.ttl"
    conforms, results_graph, _ = validate(data_path=minimal_path, inference="none")
    assert conforms is True

    summary = summarize_results(results_graph)
    assert isinstance(summary, ValidationSummary)
    assert summary.conforms is True
    assert summary.total_results == 0
    assert summary.groups == ()
    assert summary.to_dict() == {"conforms": True, "total_results": 0, "groups": []}


def test_summarize_results_groups_violations_and_caps_examples(tmp_path: Path) -> None:
    data = """
    @prefix dc: <http://purl.org/dc/elements/1.1/> .
    @prefix edm: <http://www.europeana.eu/schemas/edm/> .

    <http://performing-arts.eu/Record/TST_A>
        a edm:ProvidedCHO ;
        dc:title "A"@de ;
        dc:type "Buch"@de .

    <http://performing-arts.eu/Record/TST_B>
        a edm:ProvidedCHO ;
        dc:title "B"@de ;
        dc:type "Buch"@de .

    <http://performing-arts.eu/Record/TST_C>
        a edm:ProvidedCHO ;
        dc:title "C"@de ;
        dc:type "Buch"@de .
    """
    data_path = tmp_path / "three_invalid.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, results_graph, _ = validate(data_path=data_path, inference="none")
    assert conforms is False

    summary = summarize_results(results_graph, max_examples=2)
    assert summary.conforms is False
    assert summary.total_results == 3
    assert len(summary.groups) == 1

    group = summary.groups[0]
    assert group.count == 3
    assert group.severity == "http://www.w3.org/ns/shacl#Violation"
    assert (
        group.source_shape
        == "https://performing-arts.eu/shapes/fiddk/ProvidedCHOEdmTypeOrAbstractWorkShape"
    )
    assert group.constraint_component == "http://www.w3.org/ns/shacl#OrConstraintComponent"
    assert len(group.examples) == 2

    as_dict = summary.to_dict()
    serialized = json.dumps(as_dict)
    assert '"total_results": 3' in serialized


def test_summarize_results_rejects_negative_max_examples() -> None:
    minimal_path = ROOT / "tests" / "data" / "edm" / "valid" / "minimal.ttl"
    _, results_graph, _ = validate(data_path=minimal_path, inference="none")
    with pytest.raises(ValueError):
        summarize_results(results_graph, max_examples=-1)


def _write_invalid_uri_rdfxml(path: Path, include_shacl_violation: bool = False) -> Path:
    uri_spaces = (
        "http://performing-arts.eu/discovery/Record/"
        "BASE_ftunbuenosairrdi:oai:RDI UBA:artiaex:paper_1"
    )
    uri_template = (
        "http://performing-arts.eu/discovery/Record/"
        "BASE_ftunivfsaocarlos:oai:{{ getenv &quot;DSPACE_HOST&quot; "
        "&quot;repositorio_ufscar_br&quot; }}:ufscar_12444"
    )
    uri_multi = (
        "https://digital.blb-karlsruhe.de/foo/3112662 "
        "https://digital.blb-karlsruhe.de/foo/3112663"
    )
    uri_agent = (
        "http://performing-arts.eu/discovery/agent/"
        "SLWA_Monckton_Lionel_1861_1924&lt;br_/&gt;Caryll_Ivan_1861_1921_d._i._Tilken_Félix"
    )
    extra_cho = ""
    if include_shacl_violation:
        extra_cho = f"""
  <edm:ProvidedCHO rdf:about="{uri_spaces}">
    <dc:title>Ohne edm:type</dc:title>
    <dc:type>Buch</dc:type>
  </edm:ProvidedCHO>"""

    rdfxml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:edm="http://www.europeana.eu/schemas/edm/"
         xmlns:ore="http://www.openarchives.org/ore/terms/"
         xmlns:dc="http://purl.org/dc/elements/1.1/">
  <edm:ProvidedCHO rdf:about="{uri_template}">
    <dc:title>Test 1</dc:title>
    <dc:type>Buch</dc:type>
    <edm:type>TEXT</edm:type>
    <dc:language>pt</dc:language>
  </edm:ProvidedCHO>
  <ore:Aggregation rdf:about="http://performing-arts.eu/discovery/Aggregation/AGG_VALID">
    <edm:aggregatedCHO rdf:resource="http://performing-arts.eu/discovery/Record/VALID_CHO"/>
    <edm:dataProvider>BLB</edm:dataProvider>
    <edm:provider>FID DK</edm:provider>
    <edm:isShownAt rdf:resource="http://hdl.handle.net/${{Handle}}"/>
    <edm:isShownBy rdf:resource="{uri_multi}"/>
  </ore:Aggregation>
  <edm:ProvidedCHO rdf:about="http://performing-arts.eu/discovery/Record/VALID_CHO">
    <dc:title>Valid CHO</dc:title>
    <dc:type>Buch</dc:type>
    <edm:type>TEXT</edm:type>
    <dc:language>de</dc:language>
    <dc:creator rdf:resource="{uri_agent}"/>
  </edm:ProvidedCHO>{extra_cho}
</rdf:RDF>
"""
    path.write_text(rdfxml, encoding="utf-8")
    return path


def test_validate_detects_invalid_uris_even_when_shacl_passes(tmp_path: Path) -> None:
    data_path = _write_invalid_uri_rdfxml(
        tmp_path / "only_invalid_uris.rdf",
        include_shacl_violation=False,
    )

    conforms, results_graph, results_text = validate(
        data_path=data_path,
        data_format="xml",
        inference="none",
    )

    assert conforms is False
    assert "Conforms: False" in results_text
    assert "Results (4):" in results_text
    assert "Ungültige URI in RDF-Daten:" in results_text
    assert "${Handle}" in results_text

    summary = summarize_results(results_graph, max_examples=10)
    assert summary.conforms is False
    assert summary.total_results == 4
    assert any(
        group.constraint_component
        == "https://performing-arts.eu/shapes/fiddk/InvalidURIConstraintComponent"
        for group in summary.groups
    )
    json.dumps(summary.to_dict())


def test_validate_to_files_serializes_invalid_uris_and_writes_txt_before_rdf(
    tmp_path: Path,
) -> None:
    data_path = _write_invalid_uri_rdfxml(
        tmp_path / "mixed_invalid.rdf",
        include_shacl_violation=True,
    )
    shapes_dir = ROOT / "src" / "fiddk_validator" / "shapes"
    report_path = tmp_path / "reports" / "report.ttl"

    conforms = validate_to_files(
        data_path=data_path,
        shacl_path=shapes_dir,
        report_path=report_path,
        data_format="xml",
        inference="none",
        write_text_report=True,
    )

    assert conforms is False
    assert report_path.exists()
    txt_path = report_path.with_suffix(".txt")
    assert txt_path.exists()

    ttl_content = report_path.read_text(encoding="utf-8")
    assert "%20" in ttl_content
    assert "%7B" in ttl_content and "%7D" in ttl_content
    assert "%3Cbr_/%3E" in ttl_content
    assert "Félix" in ttl_content
    assert (
        "<https://performing-arts.eu/shapes/fiddk/ProvidedCHOEdmTypeOrAbstractWorkShape>"
        in ttl_content
        or "fiddk-sh:ProvidedCHOEdmTypeOrAbstractWorkShape" in ttl_content
    )

    parsed_report = Graph()
    parsed_report.parse(str(report_path), format="turtle")
    summary = summarize_results(parsed_report)
    assert summary.conforms is False
    assert summary.total_results == 6
    source_shapes = {group.source_shape for group in summary.groups}
    assert (
        "https://performing-arts.eu/shapes/fiddk/ProvidedCHOEdmTypeOrAbstractWorkShape"
        in source_shapes
    )
    assert "https://performing-arts.eu/shapes/fiddk/ValidURIShape" in source_shapes

    # Wenn die RDF-Serialisierung wegen eines ungültigen Formats fehlschlägt,
    # muss der Text-Report bereits geschrieben sein.
    failing_report_path = tmp_path / "failing" / "report.ttl"
    with pytest.raises(PluginException):
        validate_to_files(
            data_path=data_path,
            shacl_path=shapes_dir,
            report_path=failing_report_path,
            data_format="xml",
            report_format="unknown-rdf-format",
            inference="none",
            write_text_report=True,
        )
    assert failing_report_path.with_suffix(".txt").exists()


def test_cli_writes_reports_with_invalid_uris(tmp_path: Path) -> None:
    data_path = _write_invalid_uri_rdfxml(
        tmp_path / "cli_invalid.rdf",
        include_shacl_violation=True,
    )
    report_path = tmp_path / "cli_out" / "report.ttl"

    with pytest.raises(SystemExit) as exc_info:
        cli_main(
            [
                "-d",
                str(data_path),
                "--data-format",
                "xml",
                "-r",
                str(report_path),
            ]
        )

    assert exc_info.value.code == 2
    assert report_path.exists()
    assert report_path.with_suffix(".txt").exists()
    parsed = Graph()
    parsed.parse(str(report_path), format="turtle")
    assert len(parsed) > 0


def test_provided_cho_or_shapes_have_distinct_messages_and_groups(tmp_path: Path) -> None:
    data = """
    @prefix edm: <http://www.europeana.eu/schemas/edm/> .

    <http://performing-arts.eu/Record/TST_EMPTY>
        a edm:ProvidedCHO .
    """
    data_path = tmp_path / "empty_cho.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, results_graph, results_text = validate(data_path=data_path, inference="none")
    assert conforms is False

    summary = summarize_results(results_graph)
    by_shape = {group.source_shape: group for group in summary.groups}
    assert (
        "https://performing-arts.eu/shapes/fiddk/ProvidedCHOTitleOrDescriptionShape" in by_shape
    )
    assert (
        "https://performing-arts.eu/shapes/fiddk/ProvidedCHOSubjectTypeSpatialTemporalShape"
        in by_shape
    )
    assert (
        "https://performing-arts.eu/shapes/fiddk/ProvidedCHOEdmTypeOrAbstractWorkShape"
        in by_shape
    )
    assert (
        by_shape[
            "https://performing-arts.eu/shapes/fiddk/ProvidedCHOTitleOrDescriptionShape"
        ].sample_message
        == "Mindestens eines von dc:title oder dc:description muss angegeben sein."
    )
    assert (
        "Mindestens eines von dc:subject, dc:type, dcterms:spatial oder dcterms:temporal"
        in results_text
    )


def test_cli_strict_warnings_fails_on_warning(tmp_path: Path) -> None:
    data = """
    @prefix dc: <http://purl.org/dc/elements/1.1/> .
    @prefix edm: <http://www.europeana.eu/schemas/edm/> .

    <http://performing-arts.eu/Record/TST_TEXT_NO_LANG>
        a edm:ProvidedCHO ;
        dc:title "Programmheft ohne Sprache"@de ;
        dc:type "Programmheft" ;
        edm:type "TEXT" .
    """
    data_path = tmp_path / "text_no_lang.ttl"
    data_path.write_text(data, encoding="utf-8")

    with pytest.raises(SystemExit) as ok_exit:
        cli_main(["-d", str(data_path)])
    assert ok_exit.value.code == 0

    with pytest.raises(SystemExit) as strict_exit:
        cli_main(["-d", str(data_path), "--strict-warnings"])
    assert strict_exit.value.code == 2
