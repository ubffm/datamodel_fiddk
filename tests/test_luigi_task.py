from pathlib import Path

import luigi
from rdflib import Graph

from fiddk_validator.luigi_tasks import ValidateRDFTask


def test_validate_rdf_task_valid_dataset_creates_reports_and_succeeds(tmp_path: Path) -> None:
    # Arrange: Eingabedaten (gültiges Minimalbeispiel) und Shapes-Verzeichnis
    data_path = Path(__file__).parent / "data" / "edm" / "valid" / "minimal.ttl"
    shacl_path = Path(__file__).resolve().parents[1] / "src" / "fiddk_validator" / "shapes"
    report_path = tmp_path / "report.ttl"

    assert data_path.is_file(), f"Testdatendatei fehlt: {data_path}"
    assert shacl_path.is_dir(), f"Shapes-Verzeichnis fehlt: {shacl_path}"

    # Act: Luigi-Task ausführen
    task = ValidateRDFTask(
        data_path=str(data_path),
        shacl_path=str(shacl_path),
        report_path=str(report_path),
        inference="none",
        write_text_report=True,
        fail_on_violation=True,
    )

    success = luigi.build([task], workers=1, local_scheduler=True)

    # Assert: Erfolgreiche Ausführung und erzeugte Reports
    assert success is True, "Luigi-Task sollte erfolgreich sein (konforme Daten)."
    assert report_path.exists() and report_path.stat().st_size > 0, (
        "RDF-Report wurde nicht erstellt."
    )

    # Text-Report: Implementierungen verwenden entweder <basename>.txt
    # oder <basename>.<rdf-suffix>.txt
    txt_candidate1 = report_path.with_suffix(".txt")  # z. B. report.txt
    # z. B. report.ttl.txt
    txt_candidate2 = Path(f"{report_path}.txt")
    assert txt_candidate1.exists() or txt_candidate2.exists(), (
        "Text-Report (.txt) wurde nicht erstellt."
    )


def test_validate_rdf_task_invalid_uris_fail_on_violation_false_creates_reports(
    tmp_path: Path,
) -> None:
    uri_spaces = (
        "http://performing-arts.eu/discovery/Record/"
        "BASE_ftunbuenosairrdi:oai:RDI UBA:artiaex:paper_1"
    )
    uri_template = (
        "http://performing-arts.eu/discovery/Record/"
        "BASE_ftunivfsaocarlos:oai:{{ getenv &quot;DSPACE_HOST&quot; "
        "&quot;repositorio_ufscar_br&quot; }}:ufscar_12444"
    )
    uri_agent = (
        "http://performing-arts.eu/discovery/agent/"
        "SLWA_Monckton_Lionel_1861_1924&lt;br_/&gt;Caryll_Ivan_1861_1921_d._i._Tilken_Félix"
    )
    rdfxml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:edm="http://www.europeana.eu/schemas/edm/"
         xmlns:ore="http://www.openarchives.org/ore/terms/"
         xmlns:dc="http://purl.org/dc/elements/1.1/">
  <edm:ProvidedCHO rdf:about="{uri_spaces}">
    <dc:title>Fehlende edm:type erzeugt SHACL-Violation</dc:title>
    <dc:type>Buch</dc:type>
  </edm:ProvidedCHO>
  <edm:ProvidedCHO rdf:about="{uri_template}">
    <dc:title>Test</dc:title>
    <dc:type>Buch</dc:type>
    <edm:type>TEXT</edm:type>
    <dc:language>pt</dc:language>
  </edm:ProvidedCHO>
  <ore:Aggregation rdf:about="http://performing-arts.eu/discovery/Aggregation/AGG_1">
    <edm:aggregatedCHO rdf:resource="http://performing-arts.eu/discovery/Record/VALID_CHO"/>
    <edm:dataProvider>SLWA</edm:dataProvider>
    <edm:provider>FID DK</edm:provider>
    <edm:isShownAt rdf:resource="http://hdl.handle.net/${{Handle}}"/>
  </ore:Aggregation>
  <edm:ProvidedCHO rdf:about="http://performing-arts.eu/discovery/Record/VALID_CHO">
    <dc:title>Gültiges CHO mit defekter Agent-URI</dc:title>
    <dc:type>Buch</dc:type>
    <edm:type>TEXT</edm:type>
    <dc:language>de</dc:language>
    <dc:creator rdf:resource="{uri_agent}"/>
  </edm:ProvidedCHO>
</rdf:RDF>
"""
    data_path = tmp_path / "invalid_uris.rdf"
    data_path.write_text(rdfxml, encoding="utf-8")
    shacl_path = Path(__file__).resolve().parents[1] / "src" / "fiddk_validator" / "shapes"
    report_path = tmp_path / "out" / "report.ttl"

    task = ValidateRDFTask(
        data_path=str(data_path),
        shacl_path=str(shacl_path),
        report_path=str(report_path),
        data_format="xml",
        inference="none",
        write_text_report=True,
        fail_on_violation=False,
    )

    success = luigi.build([task], workers=1, local_scheduler=True)

    assert success is True
    assert report_path.exists() and report_path.stat().st_size > 0
    txt_path = report_path.with_suffix(".txt")
    assert txt_path.exists() and txt_path.stat().st_size > 0

    txt_content = txt_path.read_text(encoding="utf-8")
    assert "Conforms: False" in txt_content
    assert "Ungültige URI in RDF-Daten:" in txt_content

    parsed_report = Graph()
    parsed_report.parse(str(report_path), format="turtle")
    assert len(parsed_report) > 0


def test_validate_rdf_task_succeeds_with_warnings_when_fail_on_violation_true(
    tmp_path: Path,
) -> None:
    data = """
    @prefix dc: <http://purl.org/dc/elements/1.1/> .
    @prefix edm: <http://www.europeana.eu/schemas/edm/> .
    @prefix ore: <http://www.openarchives.org/ore/terms/> .

    <http://performing-arts.eu/Record/TST_WARN>
        a edm:ProvidedCHO ;
        dc:title "Analoger Text"@de ;
        dc:type "Buch" ;
        edm:type "TEXT" .

    <http://performing-arts.eu/aggregation/TST_WARN>
        a ore:Aggregation ;
        edm:aggregatedCHO <http://performing-arts.eu/Record/TST_WARN> ;
        edm:dataProvider "Beispiel-Archiv"@de ;
        edm:provider "FID Darstellende Kunst"@de .
    """
    data_path = tmp_path / "warnings_only.ttl"
    data_path.write_text(data, encoding="utf-8")
    shacl_path = Path(__file__).resolve().parents[1] / "src" / "fiddk_validator" / "shapes"
    report_path = tmp_path / "warn_report.ttl"

    task = ValidateRDFTask(
        data_path=str(data_path),
        shacl_path=str(shacl_path),
        report_path=str(report_path),
        inference="none",
        write_text_report=True,
        fail_on_violation=True,
    )

    success = luigi.build([task], workers=1, local_scheduler=True)
    assert success is True
    assert task.complete() is True
    txt_content = report_path.with_suffix(".txt").read_text(encoding="utf-8")
    assert "Conforms: True" in txt_content
    assert "Severity: sh:Warning" in txt_content
