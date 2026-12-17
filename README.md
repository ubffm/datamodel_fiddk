# fiddk – Fachinformationsdienst Darstellende Kunst – Validator & Dokumentation

Dieses Repository bündelt:
- SHACL-Shapes (TTL) für das FID DK EDM Application Profile,
- einen Validator (Python-API und CLI) auf Basis von rdflib + pySHACL,
- einen Luigi-Task für Batch‑Validierung,
- sowie begleitende fachliche Dokumentation.

Die Projektseite: https://www.performing-arts.eu  
Allgemeine Projektbeschreibung (de): http://www.ub.uni-frankfurt.de/projekte/theater.html

## Inhalte

- `src/fiddk_validator/validator.py` – Kernfunktionen `validate` und `validate_to_files` (ruft pySHACL auf, lädt RDF/Shapes, serialisiert Reports).
- `src/fiddk_validator/cli.py`, `src/fiddk_validator/__main__.py` – Kommandozeilen-Interface (`python -m fiddk_validator`).
- `src/fiddk_validator/luigi_tasks.py` – Luigi-Task `ValidateRDFTask` für Workflow/Batch.
- `src/fiddk_validator/shapes/*.ttl` – SHACL-Shapes für `Aggregation`, `ProvidedCHO`, `WebResource`, `Agent`, `Person`, `Organization`, `Place`, `TimeSpan`, `Concept`, `Event`.
- `documentation/DataModel_FIDDK_de.md` – Ausführliche Modellbeschreibung inkl. FIDDK‑Abweichungen/Erweiterungen.

## Voraussetzungen

- Python 3.10+
- Abhängigkeiten: `rdflib`, `pyshacl`, `luigi`

## Installation

- Entwicklung/Editable:
```bash
pip install -e .
```

- Alternativ ohne Installation aus dem Repo heraus nutzen (setzt nur voraus, dass `src` im `PYTHONPATH` liegt).

## CLI-Nutzung

- Mit mitgelieferten Shapes:
```bash
python -m fiddk_validator -d pfad/zur/daten.ttl -r build/shacl-report.ttl
```

- Mit eigenem Shapes‑Verzeichnis:
```bash
python -m fiddk_validator -d daten.ttl -s src/fiddk_validator/shapes -r build/report.ttl --report-format turtle
```

- Wichtige Optionen:
  - `-d/--data`: RDF-Daten
  - `-s/--shapes`: SHACL-Datei oder -Verzeichnis (optional; Standard: eingepackte Shapes)
  - `-r/--report`: Report-Datei (RDF)
  - `--data-format`, `--shapes-format`, `--report-format`: explizite Formate (z. B. `turtle`, `xml`, `json-ld`)
  - `--inference`: `none` | `rdfs` | `owlrl` (Standard `none`; `rdfs`/`owlrl` erzeugen generische Klassen wie `rdfs:Resource`/`rdf:Property`, die mit `Common.ttl` kollidieren)
  - `--no-text`: unterdrückt zusätzlichen Text‑Report (`.txt`)
  - `--strict-warnings`: wertet auch SHACL‑Warnungen (`sh:Warning`) als nicht konform (Exit‑Code `2`)

- Exit‑Codes: `0` bei Konformität (Standard: `sh:Warning`‑Meldungen werden protokolliert, zählen aber als konform), `2` bei Verstößen. Ausgabe: „Konform: ja/nein“.

## Luigi-Task

- Beispielaufruf:
```bash
python -m luigi --module fiddk_validator.luigi_tasks ValidateRDFTask --data-path daten.ttl --report-path build/report.ttl --shacl-path src/fiddk_validator/shapes --inference none --write-text-report True --fail-on-violation True
```

- Parameter (Auszug): `data_path`, `shacl_path` (optional), `report_path`, `data_format`/`shacl_format`/`report_format` (optional), `inference` (`none`), `advanced`/`debug` (False), `write_text_report` (True), `fail_on_violation` (False/True), `allow_warnings` (True; bei `False` schlagen auch `sh:Warning`s fehl).

## Python‑API

- `validate(data_path, shacl_path=None, data_format=None, shacl_format=None, inference="none", advanced=False, debug=False, allow_warnings=True) -> (conforms: bool, results_graph: rdflib.Graph, results_text: str)`
- `validate_to_files(data_path, shacl_path, report_path, ..., write_text_report=True, allow_warnings=True) -> bool`  
  Schreibt RDF‑Report (Format aus Endung oder explizit) und optional `.txt`.
- `summarize_results(results_graph, max_examples=5) -> ValidationSummary`  
  Gruppiert `sh:ValidationResult`-Einträge aus dem `results_graph` nach Shape, Constraint-Komponente, Pfad und Severity (inkl. `.to_dict()`).

## Hinweise zu den Shapes (Kurzüberblick)

- `ProvidedCHO`: `edm:type` genau 1 (eine(r) von `TEXT`/`IMAGE`/`SOUND`/`VIDEO`/`3D`), außer bei abstrakten Werk-CHOs (`dc:type` mit `gnd_4117633-9`); wenn `TEXT`, dann `dc:language` empfohlen (`sh:Warning`); `bibo:isbn`/`bibo:issn` (mehrfach möglich) mit Formatprüfung; `bf:partNumber`/`bf:shelfMark` mehrfach möglich; umfangreiche `rdau`‑Rollen.
- `Aggregation`: `edm:aggregatedCHO`, `edm:dataProvider`, `edm:provider` jeweils 1; mindestens eines von `edm:isShownAt` oder `edm:isShownBy` empfohlen (`sh:Warning`).
- `WebResource`: `dc:format` prüft MIME‑Pattern; `edm:rights` optional (0..1 IRI).
- `Agent`/`Person`/`Organization`/`Place`/`Concept`: `skos:prefLabel` pro Sprach‑Tag eindeutig; max. ein Label ohne Sprach‑Tag; `Organization`: `foaf:homepage` mehrfach als IRI möglich.
- `TimeSpan`: `edm:begin`/`edm:end` je max. 1 Literal mit ISO‑8601-/Solr-Datumsprüfung und Reihenfolgeprüfung (`edm:begin <= edm:end`, inkl. Plausibilitätswarnung bei unplausiblen v.-Chr.-Jahren); Anzeigeform via `skos:prefLabel`.
- Datums- und Intervall-Literale: typisierte XSD-Daten (`xsd:dateTime`, `xsd:date`, `xsd:gYearMonth`, `xsd:gYear`) sowie Datums-/Intervall-Literale an Datums-Properties werden auf gültige Kalenderdaten und korrekte Intervallreihenfolge geprüft.
- `Event`: `edm:happenedAt` und `edm:occurredAt` können Literal oder IRI sein; `foaf:depiction` max. 1 IRI, `foaf:homepage` mehrfach als IRI möglich.

## Dokumentation

- Fachliches Datenmodell und FIDDK‑Spezifika: `documentation/DataModel_FIDDK_de.md` (inkl. Unterschiede zu EDM und FIDDK‑Erweiterungen).

## Mitwirkung & Tests

- Änderungen an Shapes in `src/fiddk_validator/shapes/` vornehmen und mit der CLI/Validator‑API testen.
- Für automatisierte Validierung in Workflows eignet sich der Luigi‑Task.
- Pull Requests sind willkommen.

### Tests ausführen

- Dev‑Abhängigkeiten inkl. pytest installieren:
  - `pip install -e ".[dev]"`
- Tests starten:
  - `pytest -q`
- Einzelnen Test ausführen:
  - `pytest -q tests/test_validation_edm.py::test_valid_minimal_conforms`
