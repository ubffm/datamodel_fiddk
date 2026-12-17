from pathlib import Path

from fiddk_validator.validator import summarize_results, validate


def test_valid_timespan_variants_conform(tmp_path: Path) -> None:
    data = """
    @prefix edm:  <http://www.europeana.eu/schemas/edm/> .
    @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
    @prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .

    <http://performing-arts.eu/time/TST_OK_1>
        a edm:TimeSpan ;
        edm:begin "1930-01-01T00:00:00Z"^^xsd:dateTime ;
        edm:end "1930-12-31T23:59:59Z"^^xsd:dateTime .

    <http://performing-arts.eu/time/TST_OK_OPEN_END>
        a edm:TimeSpan ;
        edm:begin "1994-01-01T00:00:00Z" ;
        edm:end "*" .

    <http://performing-arts.eu/time/TST_OK_OPEN_START>
        a edm:TimeSpan ;
        edm:begin "*" ;
        edm:end "1987-12-31T23:59:59Z" .

    <http://performing-arts.eu/time/TST_OK_BC_10>
        a edm:TimeSpan ;
        skos:prefLabel "10 v. Chr."@de ;
        edm:begin "-0009-01-01T00:00:00Z" ;
        edm:end "-0009-12-31T23:59:59Z" .

    <http://performing-arts.eu/time/TST_OK_BC_RANGE>
        a edm:TimeSpan ;
        edm:begin "-0450-01-01T00:00:00Z" ;
        edm:end "-0400-12-31T23:59:59Z" .

    <http://performing-arts.eu/time/TST_OK_PARTIAL>
        a edm:TimeSpan ;
        edm:begin "1993" ;
        edm:end "1993-06-15" .

    <http://performing-arts.eu/time/TST_OK_LEAP>
        a edm:TimeSpan ;
        edm:begin "2020-02-29"^^xsd:date ;
        edm:end "2020-02-29"^^xsd:date .

    <http://performing-arts.eu/time/TST_OK_TZ>
        a edm:TimeSpan ;
        edm:begin "2020-06-21T00:00:00+02:00" ;
        edm:end "2020-06-20T22:00:00Z" .
    """
    data_path = tmp_path / "valid_timespans.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, results_graph, report = validate(data_path=data_path, inference="none")
    assert conforms is True, f"SHACL-Report:\n{report}"
    summary = summarize_results(results_graph)
    assert summary.total_results == 0


def test_timespan_wrong_order_with_negative_year_fails(tmp_path: Path) -> None:
    data = """
    @prefix dcterms: <http://purl.org/dc/terms/> .
    @prefix dc: <http://purl.org/dc/elements/1.1/> .
    @prefix edm: <http://www.europeana.eu/schemas/edm/> .

    <http://performing-arts.eu/Record/STSB_001314024>
        a edm:ProvidedCHO ;
        dc:title "Beispiel"@de ;
        dc:type "Buch" ;
        dc:language "de" ;
        edm:type "TEXT" ;
        dcterms:issued <http://performing-arts.eu/time/STSB_001314024_issued> .

    <http://performing-arts.eu/time/STSB_001314024_issued>
        a edm:TimeSpan ;
        edm:begin "1899-01-01T00:00:00Z" ;
        edm:end "-1900-12-31T23:59:59Z" .
    """
    data_path = tmp_path / "wrong_order_bc.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, results_graph, report = validate(data_path=data_path, inference="none")
    assert conforms is False, f"Erwartet: nicht konform.\n{report}"
    summary = summarize_results(results_graph)
    components = {group.constraint_component for group in summary.groups}
    assert (
        "https://performing-arts.eu/shapes/fiddk/InvalidDateRangeConstraintComponent"
        in components
    )
    assert "Ungültige Zeitspanne:" in report


def test_timespan_wrong_order_ce_and_bc_fail(tmp_path: Path) -> None:
    data = """
    @prefix edm: <http://www.europeana.eu/schemas/edm/> .

    <http://performing-arts.eu/time/gnd_4155167-9>
        a edm:TimeSpan ;
        edm:begin "1492-01-01T00:00:00Z" ;
        edm:end "1489-12-31T23:59:59Z" .

    <http://performing-arts.eu/time/gnd_3017183-0>
        a edm:TimeSpan ;
        edm:begin "1993-05-01T00:00:00Z" ;
        edm:end "1993-01-20T23:59:59Z" .

    <http://performing-arts.eu/time/BC_WRONG_ORDER>
        a edm:TimeSpan ;
        edm:begin "-0400-01-01T00:00:00Z" ;
        edm:end "-0500-12-31T23:59:59Z" .

    <http://performing-arts.eu/time/PARTIAL_WRONG_ORDER>
        a edm:TimeSpan ;
        edm:begin "1993-05" ;
        edm:end "1993-01-20" .
    """
    data_path = tmp_path / "wrong_orders.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, results_graph, report = validate(data_path=data_path, inference="none")
    assert conforms is False, f"Erwartet: nicht konform.\n{report}"
    summary = summarize_results(results_graph)
    assert summary.total_results == 4
    assert all(
        group.constraint_component
        == "https://performing-arts.eu/shapes/fiddk/InvalidDateRangeConstraintComponent"
        for group in summary.groups
    )


def test_timespan_invalid_calendar_dates_and_formats_fail(tmp_path: Path) -> None:
    data = """
    @prefix edm: <http://www.europeana.eu/schemas/edm/> .
    @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

    <http://performing-arts.eu/time/DTK_TIS_53275>
        a edm:TimeSpan ;
        edm:begin "1938-96-23T00:00:00Z"^^xsd:dateTime ;
        edm:end "1938-96-23T23:59:59Z"^^xsd:dateTime .

    <http://performing-arts.eu/time/BAD_LEAP>
        a edm:TimeSpan ;
        edm:begin "2021-02-29" .

    <http://performing-arts.eu/time/BAD_TEXT>
        a edm:TimeSpan ;
        edm:begin "ca. 1930" .

    <http://performing-arts.eu/time/BAD_HOUR>
        a edm:TimeSpan ;
        edm:end "2020-01-01T25:00:00Z" .
    """
    data_path = tmp_path / "invalid_dates.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, results_graph, report = validate(data_path=data_path, inference="none")
    assert conforms is False, f"Erwartet: nicht konform.\n{report}"
    summary = summarize_results(results_graph)
    assert summary.total_results == 5
    assert all(
        group.constraint_component
        == "https://performing-arts.eu/shapes/fiddk/InvalidDateConstraintComponent"
        for group in summary.groups
    )


def test_standalone_implausible_bc_year_emits_warning_only(tmp_path: Path) -> None:
    data = """
    @prefix edm: <http://www.europeana.eu/schemas/edm/> .

    <http://performing-arts.eu/time/TST_SUSPICIOUS_BC>
        a edm:TimeSpan ;
        edm:end "-1900-12-31T23:59:59Z" .
    """
    data_path = tmp_path / "suspicious_bc.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, results_graph, report = validate(
        data_path=data_path, inference="none", allow_warnings=True
    )
    assert conforms is True, f"Warnungen dürfen standardmäßig nicht blockieren.\n{report}"
    summary = summarize_results(results_graph)
    assert summary.total_results == 1
    assert summary.groups[0].severity == "http://www.w3.org/ns/shacl#Warning"
    assert (
        summary.groups[0].constraint_component
        == "https://performing-arts.eu/shapes/fiddk/SuspiciousBCDateConstraintComponent"
    )

    strict_conforms, _, strict_report = validate(
        data_path=data_path, inference="none", allow_warnings=False
    )
    assert strict_conforms is False, f"Im strict-Modus erwartet nicht konform.\n{strict_report}"


def test_date_property_literals_and_intervals(tmp_path: Path) -> None:
    data = """
    @prefix dc: <http://purl.org/dc/elements/1.1/> .
    @prefix dcterms: <http://purl.org/dc/terms/> .
    @prefix edm: <http://www.europeana.eu/schemas/edm/> .
    @prefix skos: <http://www.w3.org/2004/02/skos/core#> .
    @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

    <http://performing-arts.eu/event/gnd_3017183-0>
        a edm:Event ;
        skos:prefLabel "Beispiel-Ereignis"@de ;
        edm:occurredAt "[1993-05-01T00:00:00Z TO 1993-01-20T23:59:59Z]" .

    <http://performing-arts.eu/Record/TST_DATE_LIT_BAD>
        a edm:ProvidedCHO ;
        dc:title "Beispiel"@de ;
        dc:type "Buch" ;
        dc:language "de" ;
        edm:type "TEXT" ;
        dcterms:created "1938-96-23T00:00:00Z"^^xsd:dateTime ;
        dcterms:issued "1492-01-01T00:00:00Z_1489-12-31T23:59:59Z" .

    <http://performing-arts.eu/Record/TST_DATE_FREETEXT_OK>
        a edm:ProvidedCHO ;
        dc:title "Spielzeitheft"@de ;
        dc:type "Buch" ;
        dc:language "de" ;
        edm:type "TEXT" ;
        dcterms:temporal "1938-39" ;
        dcterms:issued "ca. 1930" ;
        dcterms:created "2020-06-21T00:00:00Z_2020-06-21T23:59:59Z" .
    """
    data_path = tmp_path / "date_literals.ttl"
    data_path.write_text(data, encoding="utf-8")

    conforms, results_graph, report = validate(data_path=data_path, inference="none")
    assert conforms is False, f"Erwartet: nicht konform.\n{report}"
    summary = summarize_results(results_graph)
    assert summary.total_results == 3
    focus_nodes = {ex.focus_node for group in summary.groups for ex in group.examples}
    assert "http://performing-arts.eu/event/gnd_3017183-0" in focus_nodes
    assert "http://performing-arts.eu/Record/TST_DATE_LIT_BAD" in focus_nodes
    assert "http://performing-arts.eu/Record/TST_DATE_FREETEXT_OK" not in focus_nodes
