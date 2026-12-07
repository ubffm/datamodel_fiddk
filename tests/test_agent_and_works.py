from pathlib import Path

from fiddk_validator.validator import validate


def test_edm_agent_fallback_conforms(tmp_path: Path) -> None:
    data = """
    @prefix dc:   <http://purl.org/dc/elements/1.1/> .
    @prefix edm:  <http://www.europeana.eu/schemas/edm/> .
    @prefix ore:  <http://www.openarchives.org/ore/terms/> .
    @prefix skos: <http://www.w3.org/2004/02/skos/core#> .

    <http://performing-arts.eu/agent/TST_agent_1>
        a edm:Agent ;
        skos:prefLabel "Unbekannte Entität"@de .

    <http://performing-arts.eu/Record/TST_agent_cho>
        a edm:ProvidedCHO ;
        dc:title "Programmheft"@de ;
        dc:creator <http://performing-arts.eu/agent/TST_agent_1> ;
        dc:type "Programmheft" ;
        dc:language "de" ;
        edm:type "TEXT" .

    <http://performing-arts.eu/aggregation/TST_agent_cho>
        a ore:Aggregation ;
        edm:aggregatedCHO <http://performing-arts.eu/Record/TST_agent_cho> ;
        edm:isShownAt <https://example.org/record/TST_agent_cho> ;
        edm:dataProvider "Beispiel-Archiv"@de ;
        edm:provider "FID Darstellende Kunst"@de .
    """
    data_path = tmp_path / "agent_fallback.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, _results_graph, results_text = validate(data_path=data_path, inference="none")
    assert conforms is True, f"Erwartet: konform für edm:Agent-Fallback.\nReport:\n{results_text}"


def test_edm_agent_duplicate_pref_label_without_lang_fails(tmp_path: Path) -> None:
    data = """
    @prefix edm:  <http://www.europeana.eu/schemas/edm/> .
    @prefix skos: <http://www.w3.org/2004/02/skos/core#> .

    <http://performing-arts.eu/agent/TST_agent_2>
        a edm:Agent ;
        skos:prefLabel "Name 1" ;
        skos:prefLabel "Name 2" .
    """
    data_path = tmp_path / "agent_invalid_preflabel.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, _results_graph, results_text = validate(data_path=data_path, inference="none")
    assert conforms is False, (
        "Erwartet: nicht konform (2x skos:prefLabel ohne Sprach-Tag auf edm:Agent).\n"
        f"Report:\n{results_text}"
    )


def test_abstract_work_cho_without_edm_type_conforms(tmp_path: Path) -> None:
    data = """
    @prefix dc:   <http://purl.org/dc/elements/1.1/> .
    @prefix edm:  <http://www.europeana.eu/schemas/edm/> .
    @prefix skos: <http://www.w3.org/2004/02/skos/core#> .

    <http://performing-arts.eu/discovery/concept/gnd_4117633-9>
        a skos:Concept ;
        skos:prefLabel "Werk"@de .

    <http://performing-arts.eu/Record/TST_work_1>
        a edm:ProvidedCHO ;
        dc:title "Dreigroschenoper"@de ;
        dc:type <http://performing-arts.eu/discovery/concept/gnd_4117633-9> ;
        dc:type "Musiktheater"@de .
    """
    data_path = tmp_path / "work_valid.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, _results_graph, results_text = validate(data_path=data_path, inference="none")
    assert conforms is True, (
        "Erwartet: konform für abstraktes Werk-CHO (gnd_4117633-9) ohne edm:type.\n"
        f"Report:\n{results_text}"
    )


def test_abstract_work_cho_with_canonical_concept_uri_conforms(tmp_path: Path) -> None:
    data = """
    @prefix dc:   <http://purl.org/dc/elements/1.1/> .
    @prefix edm:  <http://www.europeana.eu/schemas/edm/> .

    <http://performing-arts.eu/Record/TST_work_2>
        a edm:ProvidedCHO ;
        dc:title "Faust"@de ;
        dc:type <http://performing-arts.eu/concept/gnd_4117633-9> .
    """
    data_path = tmp_path / "work_canonical_uri.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, _results_graph, results_text = validate(data_path=data_path, inference="none")
    assert conforms is True, (
        "Erwartet: konform für Werk-CHO mit kanonischer Concept-URI.\n"
        f"Report:\n{results_text}"
    )


def test_abstract_work_cho_with_invalid_edm_type_fails(tmp_path: Path) -> None:
    data = """
    @prefix dc:   <http://purl.org/dc/elements/1.1/> .
    @prefix edm:  <http://www.europeana.eu/schemas/edm/> .

    <http://performing-arts.eu/Record/TST_work_3>
        a edm:ProvidedCHO ;
        dc:title "Faust"@de ;
        dc:type <http://performing-arts.eu/discovery/concept/gnd_4117633-9> ;
        edm:type "WORK" .
    """
    data_path = tmp_path / "work_invalid_edm_type.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, _results_graph, results_text = validate(data_path=data_path, inference="none")
    assert conforms is False, (
        "Erwartet: nicht konform bei ungültigem edm:type auch auf Werk-CHO.\n"
        f"Report:\n{results_text}"
    )


def test_regular_cho_with_dc_type_but_without_edm_type_fails(tmp_path: Path) -> None:
    data = """
    @prefix dc:   <http://purl.org/dc/elements/1.1/> .
    @prefix edm:  <http://www.europeana.eu/schemas/edm/> .

    <http://performing-arts.eu/Record/TST_book_1>
        a edm:ProvidedCHO ;
        dc:title "Reguläres Buch ohne edm:type"@de ;
        dc:type "Buch"@de .
    """
    data_path = tmp_path / "book_missing_edm_type.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, _results_graph, results_text = validate(data_path=data_path, inference="none")
    assert conforms is False, (
        "Erwartet: nicht konform (reguläres CHO mit dc:type 'Buch', aber ohne edm:type).\n"
        f"Report:\n{results_text}"
    )
