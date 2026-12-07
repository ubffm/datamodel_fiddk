import json
import os
from pathlib import Path

import pytest

from fiddk_validator import (
    ValidationSummary,
    summarize_results,
    validate,
)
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
    assert group.source_shape == "https://performing-arts.eu/shapes/fiddk/ProvidedCHOShape"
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
