from pathlib import Path

from fiddk_validator.validator import validate


def test_shapes_use_canonical_rdau_prefix_without_www() -> None:
    shapes_dir = (
        Path(__file__).resolve().parents[1] / "src" / "fiddk_validator" / "shapes"
    )
    for shape_file in shapes_dir.glob("*.ttl"):
        content = shape_file.read_text(encoding="utf-8")
        assert "www.rdaregistry.info" not in content, (
            f"Unerwartetes 'www.rdaregistry.info' in {shape_file.name}"
        )


def test_person_date_of_birth_max_count_with_canonical_rdau(tmp_path: Path) -> None:
    data = """
    @prefix ex:   <http://example.org/> .
    @prefix foaf: <http://xmlns.com/foaf/0.1/> .
    @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
    @prefix rdau: <http://rdaregistry.info/Elements/u/> .

    ex:p a foaf:Person ;
        skos:prefLabel "Max Mustermann"@de ;
        rdau:P60599 "1900-01-01" ;
        rdau:P60599 "1901-01-01" .
    """
    data_path = tmp_path / "person_two_births.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, _results_graph, results_text = validate(
        data_path=data_path,
        shacl_path=None,
        inference="none",
        advanced=False,
        debug=False,
    )

    assert conforms is False, (
        f"Erwartet: nicht konform (2x rdau:P60599 auf Person).\nReport:\n{results_text}"
    )


def test_person_date_of_death_max_count_with_canonical_rdau(tmp_path: Path) -> None:
    data = """
    @prefix ex:   <http://example.org/> .
    @prefix foaf: <http://xmlns.com/foaf/0.1/> .
    @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
    @prefix rdau: <http://rdaregistry.info/Elements/u/> .

    ex:p a foaf:Person ;
        skos:prefLabel "Max Mustermann"@de ;
        rdau:P60598 "1980-01-01" ;
        rdau:P60598 "1981-01-01" .
    """
    data_path = tmp_path / "person_two_deaths.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, _results_graph, results_text = validate(
        data_path=data_path,
        shacl_path=None,
        inference="none",
        advanced=False,
        debug=False,
    )

    assert conforms is False, (
        f"Erwartet: nicht konform (2x rdau:P60598 auf Person).\nReport:\n{results_text}"
    )


def test_person_single_birth_and_death_conforms_with_canonical_rdau(
    tmp_path: Path,
) -> None:
    data = """
    @prefix ex:   <http://example.org/> .
    @prefix foaf: <http://xmlns.com/foaf/0.1/> .
    @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
    @prefix rdau: <http://rdaregistry.info/Elements/u/> .

    ex:p a foaf:Person ;
        skos:prefLabel "Max Mustermann"@de ;
        rdau:P60599 "1900-01-01" ;
        rdau:P60598 "1980-01-01" .
    """
    data_path = tmp_path / "person_valid_dates.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, _results_graph, results_text = validate(
        data_path=data_path,
        shacl_path=None,
        inference="none",
        advanced=False,
        debug=False,
    )

    assert conforms is True, (
        f"Erwartet: konform (je 1x rdau:P60599 / rdau:P60598).\nReport:\n{results_text}"
    )
