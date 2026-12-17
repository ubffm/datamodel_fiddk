from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import quote

from pyshacl import validate as shacl_validate
from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF, XSD
from rdflib.term import Node
from rdflib.util import guess_format as rdflib_guess_format

Pathish = str | Path
SH = Namespace("http://www.w3.org/ns/shacl#")
DC = Namespace("http://purl.org/dc/elements/1.1/")
DCTERMS = Namespace("http://purl.org/dc/terms/")
EDM = Namespace("http://www.europeana.eu/schemas/edm/")
RDAU = Namespace("http://rdaregistry.info/Elements/u/")
FIDDK_SH = Namespace("https://performing-arts.eu/shapes/fiddk/")
VALID_URI_SHAPE = FIDDK_SH.ValidURIShape
INVALID_URI_CONSTRAINT = FIDDK_SH.InvalidURIConstraintComponent
TIMESPAN_DATE_FORMAT_SHAPE = FIDDK_SH.TimeSpanDateFormatShape
TIMESPAN_DATE_ORDER_SHAPE = FIDDK_SH.TimeSpanDateOrderShape
TIMESPAN_DATE_PLAUSIBILITY_SHAPE = FIDDK_SH.TimeSpanDatePlausibilityShape
INVALID_DATE_CONSTRAINT = FIDDK_SH.InvalidDateConstraintComponent
INVALID_DATE_RANGE_CONSTRAINT = FIDDK_SH.InvalidDateRangeConstraintComponent
SUSPICIOUS_BC_DATE_CONSTRAINT = FIDDK_SH.SuspiciousBCDateConstraintComponent

_INVALID_URI_CHARS = frozenset('<>" {}|\\^`')
_XSD_DATE_DATATYPES = frozenset({XSD.dateTime, XSD.date, XSD.gYearMonth, XSD.gYear})
_DATE_LITERAL_PROPERTIES = frozenset(
    {
        DC.date,
        DCTERMS.created,
        DCTERMS.issued,
        DCTERMS.temporal,
        EDM.occurredAt,
        RDAU.P60074,
        RDAU.P60524,
        RDAU.P60525,
        RDAU.P60598,
        RDAU.P60599,
    }
)
_MIN_PLAUSIBLE_YEAR = -1000

_YEAR_RE = re.compile(r"^(-?\d{4})$")
_YEAR_MONTH_RE = re.compile(r"^(-?\d{4})-(\d{2})$")
_DATE_RE = re.compile(r"^(-?\d{4})-(\d{2})-(\d{2})$")
_DATETIME_RE = re.compile(
    r"^(-?\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:\d{2})?$"
)
_SOLR_RANGE_RE = re.compile(r"^\[(.+?)\s+TO\s+(.+?)\]$")
_ISO_LIKE_BOUND_RE = re.compile(r"^-?\d{4}(?:-\d{2}){0,2}(?:T.*)?$")
_ISO_FULL_DATE_LOOKALIKE_RE = re.compile(r"^-?\d{4}-\d{2}-\d{2}(?:T.*)?$")
_TURTLE_LIKE_FORMATS = frozenset(
    {
        "turtle",
        "ttl",
        "turtle2",
        "n3",
        "nt",
        "nt11",
        "ntriples",
        "trig",
        "nquads",
        "text/turtle",
        "application/x-turtle",
        "application/n-triples",
        "text/n3",
        "application/trig",
        "application/n-quads",
    }
)


@dataclass(frozen=True)
class ValidationExample:
    focus_node: str | None
    value: str | None = None
    message: str | None = None

    def to_dict(self) -> dict[str, str | None]:
        return {
            "focus_node": self.focus_node,
            "value": self.value,
            "message": self.message,
        }


@dataclass(frozen=True)
class ValidationResultGroup:
    severity: str | None
    source_shape: str | None
    constraint_component: str | None
    result_path: str | None
    count: int
    sample_message: str | None = None
    examples: tuple[ValidationExample, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "source_shape": self.source_shape,
            "constraint_component": self.constraint_component,
            "result_path": self.result_path,
            "count": self.count,
            "sample_message": self.sample_message,
            "examples": [ex.to_dict() for ex in self.examples],
        }


@dataclass(frozen=True)
class ValidationSummary:
    conforms: bool
    total_results: int
    groups: tuple[ValidationResultGroup, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "conforms": self.conforms,
            "total_results": self.total_results,
            "groups": [group.to_dict() for group in self.groups],
        }


def _resolve_format(path: Pathish, provided: str | None) -> str | None:
    if provided:
        return provided
    try:
        return rdflib_guess_format(str(path))
    except Exception:
        return None


def _clone_graph(source: Graph) -> Graph:
    cloned = Graph()
    for prefix, namespace in source.namespace_manager.namespaces():
        cloned.bind(prefix, namespace)
    for triple in source:
        cloned.add(triple)
    return cloned


@lru_cache(maxsize=1)
def _load_default_shapes_graph() -> Graph:
    shacl_graph = Graph()
    shapes_dir = resources.files("fiddk_validator").joinpath("shapes")
    loaded = False
    if shapes_dir.is_dir():
        entries = sorted(shapes_dir.iterdir(), key=lambda entry: entry.name)
        for entry in entries:
            if entry.is_file() and entry.name.endswith(".ttl"):
                shacl_graph.parse(data=entry.read_text(encoding="utf-8"), format="turtle")
                loaded = True
    else:
        entry = resources.files("fiddk_validator").joinpath("shapes").joinpath("fiddk.ttl")
        if entry.is_file():
            shacl_graph.parse(data=entry.read_text(encoding="utf-8"), format="turtle")
            loaded = True
    if not loaded:
        raise FileNotFoundError("Eingepackte SHACL-Shapes wurden nicht gefunden.")
    return shacl_graph


@lru_cache(maxsize=16)
def _load_path_shapes_graph(
    resolved_path: str,
    shacl_format: str | None,
    _file_signature: tuple[tuple[str, int, int], ...],
) -> Graph:
    shacl_graph = Graph()
    spath = Path(resolved_path)
    if spath.is_dir():
        for entry in sorted(spath.iterdir(), key=lambda p: p.name):
            if entry.is_file():
                fmt = (
                    _resolve_format(entry, shacl_format)
                    or rdflib_guess_format(entry.name)
                    or "turtle"
                )
                shacl_graph.parse(str(entry), format=fmt)
    else:
        shacl_graph.parse(str(spath), format=_resolve_format(spath, shacl_format))
    return shacl_graph


def _load_shapes_graph(
    shacl_path: Pathish | None = None,
    shacl_format: str | None = None,
) -> Graph:
    if shacl_path is None:
        return _clone_graph(_load_default_shapes_graph())

    spath = Path(shacl_path).resolve()
    if spath.is_dir():
        file_signature = tuple(
            (entry.name, stat.st_mtime_ns, stat.st_size)
            for entry in sorted(spath.iterdir(), key=lambda p: p.name)
            if entry.is_file()
            for stat in (entry.stat(),)
        )
    else:
        stat = spath.stat()
        file_signature = ((spath.name, stat.st_mtime_ns, stat.st_size),)

    cached = _load_path_shapes_graph(str(spath), shacl_format, file_signature)
    return _clone_graph(cached)


def _node_to_str(node: Node | None) -> str | None:
    if node is None:
        return None
    return str(node)


def _format_source_shape(node: Node | None) -> str | None:
    if isinstance(node, URIRef):
        return str(node)
    return None


def _format_result_path(node: Node | None, graph: Graph) -> str | None:
    if node is None:
        return None
    if isinstance(node, BNode):
        return node.n3(graph.namespace_manager)
    return str(node)


def summarize_results(results_graph: Graph, max_examples: int = 5) -> ValidationSummary:
    if max_examples < 0:
        raise ValueError("max_examples muss >= 0 sein.")

    report_nodes = list(results_graph.subjects(RDF.type, SH.ValidationReport))
    conforms_val: bool | None = None
    result_nodes: list[Node] = []
    seen_results: set[Node] = set()

    for report in report_nodes:
        if conforms_val is None:
            for val in results_graph.objects(report, SH.conforms):
                try:
                    conforms_val = bool(val.toPython())
                except Exception:
                    conforms_val = str(val).strip().lower() == "true"
                break
        for res in results_graph.objects(report, SH.result):
            if res not in seen_results:
                seen_results.add(res)
                result_nodes.append(res)

    if not result_nodes:
        for res in results_graph.subjects(RDF.type, SH.ValidationResult):
            if res not in seen_results:
                seen_results.add(res)
                result_nodes.append(res)

    grouped_examples: dict[
        tuple[str | None, str | None, str | None, str | None],
        list[ValidationExample],
    ] = defaultdict(list)
    grouped_counts: dict[tuple[str | None, str | None, str | None, str | None], int] = defaultdict(
        int
    )
    grouped_sample_msg: dict[
        tuple[str | None, str | None, str | None, str | None],
        str | None,
    ] = {}

    for res in result_nodes:
        severity = _node_to_str(next(results_graph.objects(res, SH.resultSeverity), None))
        source_shape = _format_source_shape(next(results_graph.objects(res, SH.sourceShape), None))
        constraint_component = _node_to_str(
            next(results_graph.objects(res, SH.sourceConstraintComponent), None)
        )
        result_path = _format_result_path(
            next(results_graph.objects(res, SH.resultPath), None),
            results_graph,
        )
        focus_node = _node_to_str(next(results_graph.objects(res, SH.focusNode), None))
        value = _node_to_str(next(results_graph.objects(res, SH.value), None))
        message = _node_to_str(next(results_graph.objects(res, SH.resultMessage), None))

        key = (severity, source_shape, constraint_component, result_path)
        grouped_counts[key] += 1
        if key not in grouped_sample_msg and message is not None:
            grouped_sample_msg[key] = message
        if len(grouped_examples[key]) < max_examples:
            grouped_examples[key].append(
                ValidationExample(
                    focus_node=focus_node,
                    value=value,
                    message=message,
                )
            )

    groups = tuple(
        ValidationResultGroup(
            severity=key[0],
            source_shape=key[1],
            constraint_component=key[2],
            result_path=key[3],
            count=count,
            sample_message=grouped_sample_msg.get(key),
            examples=tuple(grouped_examples[key]),
        )
        for key, count in sorted(
            grouped_counts.items(),
            key=lambda item: (
                -item[1],
                item[0][0] or "",
                item[0][1] or "",
                item[0][2] or "",
                item[0][3] or "",
            ),
        )
    )

    total_results = len(result_nodes)
    conforms = conforms_val if conforms_val is not None else (total_results == 0)
    return ValidationSummary(
        conforms=conforms,
        total_results=total_results,
        groups=groups,
    )


def _is_invalid_uri_char(ch: str) -> bool:
    code = ord(ch)
    return code <= 0x20 or code == 0x7F or ch in _INVALID_URI_CHARS or ch.isspace()


def _has_invalid_uri_chars(uri: str) -> bool:
    return any(_is_invalid_uri_char(ch) for ch in uri)


def _sanitize_uri_str(uri: str) -> str:
    if not _has_invalid_uri_chars(uri):
        return uri
    return "".join(quote(ch, safe="") if _is_invalid_uri_char(ch) else ch for ch in uri)


def _sanitize_graph_uris(source: Graph) -> tuple[Graph, bool]:
    changed = False
    sanitized = Graph()
    for prefix, namespace in source.namespace_manager.namespaces():
        ns_str = str(namespace)
        clean_ns = _sanitize_uri_str(ns_str)
        if clean_ns != ns_str:
            changed = True
            sanitized.bind(prefix, URIRef(clean_ns), override=True)
        else:
            sanitized.bind(prefix, namespace, override=True)

    for s, p, o in source:
        if isinstance(s, URIRef):
            clean_s = _sanitize_uri_str(str(s))
            if clean_s != str(s):
                changed = True
                s = URIRef(clean_s)
        if isinstance(p, URIRef):
            clean_p = _sanitize_uri_str(str(p))
            if clean_p != str(p):
                changed = True
                p = URIRef(clean_p)
        if isinstance(o, URIRef):
            clean_o = _sanitize_uri_str(str(o))
            if clean_o != str(o):
                changed = True
                o = URIRef(clean_o)
        elif isinstance(o, Literal) and o.datatype is not None:
            clean_dt = _sanitize_uri_str(str(o.datatype))
            if clean_dt != str(o.datatype):
                changed = True
                o = Literal(str(o), datatype=URIRef(clean_dt))
        sanitized.add((s, p, o))

    return sanitized, changed


def _serialize_results_graph(results_graph: Graph, fmt: str) -> str:
    fmt_norm = fmt.strip().lower()
    graph_to_serialize = results_graph

    if fmt_norm in _TURTLE_LIKE_FORMATS:
        has_invalid = any(
            (isinstance(term, URIRef) and _has_invalid_uri_chars(str(term)))
            or (
                isinstance(term, Literal)
                and term.datatype is not None
                and _has_invalid_uri_chars(str(term.datatype))
            )
            for triple in results_graph
            for term in triple
        ) or any(
            _has_invalid_uri_chars(str(ns))
            for _, ns in results_graph.namespace_manager.namespaces()
        )
        if has_invalid:
            graph_to_serialize, _ = _sanitize_graph_uris(results_graph)

    try:
        serialized = graph_to_serialize.serialize(format=fmt)
    except Exception:
        if graph_to_serialize is not results_graph:
            raise
        candidate, changed = _sanitize_graph_uris(results_graph)
        if not changed:
            raise
        serialized = candidate.serialize(format=fmt)

    if isinstance(serialized, bytes):
        return serialized.decode("utf-8")
    return serialized


@dataclass(frozen=True)
class _CustomValidationIssue:
    severity: URIRef
    source_shape: URIRef
    constraint_component: URIRef
    focus_node: Node
    result_path: URIRef | None
    value: Node
    message: str


@dataclass(frozen=True)
class _ParsedDateBound:
    year: int | None
    is_wildcard: bool
    start_us: int | None
    end_us: int | None


def _is_leap_year(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _days_in_month(year: int, month: int) -> int:
    if month == 2:
        return 29 if _is_leap_year(year) else 28
    return (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[month - 1]


def _to_ordinal(year: int, month: int, day: int) -> int:
    y_prev = year - 1
    days_before_year = y_prev * 365 + y_prev // 4 - y_prev // 100 + y_prev // 400
    days_before_month = sum(_days_in_month(year, mm) for mm in range(1, month))
    return days_before_year + days_before_month + day


def _to_utc_microseconds(
    year: int,
    month: int,
    day: int,
    hour: int,
    minute: int,
    second: int,
    microsecond: int = 0,
    tz_offset_seconds: int = 0,
) -> int:
    ordinal = _to_ordinal(year, month, day)
    total_seconds = ((ordinal * 24 + hour) * 60 + minute) * 60 + second - tz_offset_seconds
    return total_seconds * 1_000_000 + microsecond


def _parse_iso_solr_date(
    raw_value: str,
    datatype: URIRef | None = None,
    allow_wildcard: bool = True,
) -> _ParsedDateBound | None:
    text = raw_value.strip()
    if not text:
        return None

    if text == "*":
        if not allow_wildcard:
            return None
        if datatype is not None and datatype != XSD.string:
            return None
        return _ParsedDateBound(year=None, is_wildcard=True, start_us=None, end_us=None)

    if datatype is not None and datatype not in {XSD.string, *_XSD_DATE_DATATYPES}:
        return None

    if datatype in (None, XSD.string, XSD.gYear):
        match = _YEAR_RE.match(text)
        if match:
            year = int(match.group(1))
            return _ParsedDateBound(
                year=year,
                is_wildcard=False,
                start_us=_to_utc_microseconds(year, 1, 1, 0, 0, 0, 0),
                end_us=_to_utc_microseconds(year, 12, 31, 23, 59, 59, 999_999),
            )
        if datatype == XSD.gYear:
            return None

    if datatype in (None, XSD.string, XSD.gYearMonth):
        match = _YEAR_MONTH_RE.match(text)
        if match:
            year = int(match.group(1))
            month = int(match.group(2))
            if not (1 <= month <= 12):
                return None
            last_day = _days_in_month(year, month)
            return _ParsedDateBound(
                year=year,
                is_wildcard=False,
                start_us=_to_utc_microseconds(year, month, 1, 0, 0, 0, 0),
                end_us=_to_utc_microseconds(year, month, last_day, 23, 59, 59, 999_999),
            )
        if datatype == XSD.gYearMonth:
            return None

    if datatype in (None, XSD.string, XSD.date):
        match = _DATE_RE.match(text)
        if match:
            year = int(match.group(1))
            month = int(match.group(2))
            day = int(match.group(3))
            if not (1 <= month <= 12):
                return None
            if not (1 <= day <= _days_in_month(year, month)):
                return None
            return _ParsedDateBound(
                year=year,
                is_wildcard=False,
                start_us=_to_utc_microseconds(year, month, day, 0, 0, 0, 0),
                end_us=_to_utc_microseconds(year, month, day, 23, 59, 59, 999_999),
            )
        if datatype == XSD.date:
            return None

    if datatype in (None, XSD.string, XSD.dateTime):
        match = _DATETIME_RE.match(text)
        if match:
            year = int(match.group(1))
            month = int(match.group(2))
            day = int(match.group(3))
            hour = int(match.group(4))
            minute = int(match.group(5))
            second = int(match.group(6))
            frac_str = match.group(7)
            tz_str = match.group(8)

            if not (1 <= month <= 12):
                return None
            if not (1 <= day <= _days_in_month(year, month)):
                return None
            if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
                return None

            microsecond = int((frac_str + "000000")[:6]) if frac_str else 0
            tz_offset_seconds = 0
            if tz_str and tz_str != "Z":
                sign = 1 if tz_str[0] == "+" else -1
                tz_h = int(tz_str[1:3])
                tz_m = int(tz_str[4:6])
                if not (0 <= tz_h <= 23 and 0 <= tz_m <= 59):
                    return None
                tz_offset_seconds = sign * (tz_h * 3600 + tz_m * 60)

            instant = _to_utc_microseconds(
                year,
                month,
                day,
                hour,
                minute,
                second,
                microsecond=microsecond,
                tz_offset_seconds=tz_offset_seconds,
            )
            return _ParsedDateBound(
                year=year,
                is_wildcard=False,
                start_us=instant,
                end_us=instant,
            )

    return None


def _is_fiddk_underscore_interval(text: str) -> tuple[str, str] | None:
    if text.count("_") != 1:
        return None
    left, right = (part.strip() for part in text.split("_", 1))
    if not left or not right:
        return None
    left_ok = left == "*" or bool(_ISO_LIKE_BOUND_RE.match(left))
    right_ok = right == "*" or bool(_ISO_LIKE_BOUND_RE.match(right))
    if not (left_ok and right_ok):
        return None
    has_date_separator = any(
        ("-" in part.lstrip("-") or "T" in part) for part in (left, right) if part != "*"
    )
    if not has_date_separator:
        return None
    return left, right


def _find_invalid_uri_issues(data_graph: Graph) -> list[_CustomValidationIssue]:
    issues: list[_CustomValidationIssue] = []
    seen: set[tuple[Node, URIRef | None, URIRef]] = set()

    def _add_uri_issue(focus_node: Node, result_path: URIRef | None, invalid_uri: URIRef) -> None:
        key = (focus_node, result_path, invalid_uri)
        if key not in seen:
            seen.add(key)
            issues.append(
                _CustomValidationIssue(
                    severity=SH.Violation,
                    source_shape=VALID_URI_SHAPE,
                    constraint_component=INVALID_URI_CONSTRAINT,
                    focus_node=focus_node,
                    result_path=result_path,
                    value=invalid_uri,
                    message=f"Ungültige URI in RDF-Daten: {invalid_uri}",
                )
            )

    for s, p, o in data_graph:
        if isinstance(s, URIRef) and _has_invalid_uri_chars(str(s)):
            _add_uri_issue(s, None, s)
        if isinstance(p, URIRef) and _has_invalid_uri_chars(str(p)):
            _add_uri_issue(s, p, p)
        if isinstance(o, URIRef) and _has_invalid_uri_chars(str(o)):
            path_node = p if isinstance(p, URIRef) else None
            _add_uri_issue(s, path_node, o)
        elif (
            isinstance(o, Literal)
            and o.datatype is not None
            and _has_invalid_uri_chars(str(o.datatype))
        ):
            path_node = p if isinstance(p, URIRef) else None
            _add_uri_issue(s, path_node, o.datatype)

    issues.sort(
        key=lambda item: (
            str(item.focus_node),
            str(item.result_path) if item.result_path is not None else "",
            str(item.value),
        )
    )
    return issues


def _find_date_issues(data_graph: Graph) -> list[_CustomValidationIssue]:
    issues: list[_CustomValidationIssue] = []
    seen: set[tuple[URIRef, URIRef, URIRef, Node, URIRef | None, Node]] = set()

    def _add_issue(
        severity: URIRef,
        source_shape: URIRef,
        constraint_component: URIRef,
        focus_node: Node,
        result_path: URIRef | None,
        value: Node,
        message: str,
    ) -> None:
        key = (severity, source_shape, constraint_component, focus_node, result_path, value)
        if key not in seen:
            seen.add(key)
            issues.append(
                _CustomValidationIssue(
                    severity=severity,
                    source_shape=source_shape,
                    constraint_component=constraint_component,
                    focus_node=focus_node,
                    result_path=result_path,
                    value=value,
                    message=message,
                )
            )

    def _check_plausible_year(
        parsed: _ParsedDateBound,
        focus_node: Node,
        result_path: URIRef | None,
        value: Literal,
        label: str,
    ) -> None:
        if parsed.year is not None and parsed.year < _MIN_PLAUSIBLE_YEAR:
            _add_issue(
                severity=SH.Warning,
                source_shape=TIMESPAN_DATE_PLAUSIBILITY_SHAPE,
                constraint_component=SUSPICIOUS_BC_DATE_CONSTRAINT,
                focus_node=focus_node,
                result_path=result_path,
                value=value,
                message=(
                    f"Unplausibles v.-Chr.-Datum in {label} (Jahr {parsed.year}): {value}"
                ),
            )

    # 1) edm:TimeSpan-Ressourcen (bzw. alle Subjekte mit edm:begin / edm:end)
    timespan_subjects: set[Node] = set(data_graph.subjects(RDF.type, EDM.TimeSpan))
    timespan_subjects.update(data_graph.subjects(EDM.begin, None))
    timespan_subjects.update(data_graph.subjects(EDM.end, None))

    for subject in timespan_subjects:
        begins: list[tuple[Literal, _ParsedDateBound]] = []
        ends: list[tuple[Literal, _ParsedDateBound]] = []

        for obj in data_graph.objects(subject, EDM.begin):
            if not isinstance(obj, Literal):
                continue
            parsed = _parse_iso_solr_date(str(obj), datatype=obj.datatype, allow_wildcard=True)
            if parsed is None:
                _add_issue(
                    severity=SH.Violation,
                    source_shape=TIMESPAN_DATE_FORMAT_SHAPE,
                    constraint_component=INVALID_DATE_CONSTRAINT,
                    focus_node=subject,
                    result_path=EDM.begin,
                    value=obj,
                    message=f"Ungültiges Datumsformat in edm:begin: {obj}",
                )
            else:
                begins.append((obj, parsed))
                _check_plausible_year(parsed, subject, EDM.begin, obj, "edm:begin")

        for obj in data_graph.objects(subject, EDM.end):
            if not isinstance(obj, Literal):
                continue
            parsed = _parse_iso_solr_date(str(obj), datatype=obj.datatype, allow_wildcard=True)
            if parsed is None:
                _add_issue(
                    severity=SH.Violation,
                    source_shape=TIMESPAN_DATE_FORMAT_SHAPE,
                    constraint_component=INVALID_DATE_CONSTRAINT,
                    focus_node=subject,
                    result_path=EDM.end,
                    value=obj,
                    message=f"Ungültiges Datumsformat in edm:end: {obj}",
                )
            else:
                ends.append((obj, parsed))
                _check_plausible_year(parsed, subject, EDM.end, obj, "edm:end")

        for begin_lit, begin_parsed in begins:
            if begin_parsed.is_wildcard or begin_parsed.start_us is None:
                continue
            for end_lit, end_parsed in ends:
                if end_parsed.is_wildcard or end_parsed.end_us is None:
                    continue
                if begin_parsed.start_us > end_parsed.end_us:
                    _add_issue(
                        severity=SH.Violation,
                        source_shape=TIMESPAN_DATE_ORDER_SHAPE,
                        constraint_component=INVALID_DATE_RANGE_CONSTRAINT,
                        focus_node=subject,
                        result_path=None,
                        value=Literal(f"[{begin_lit} TO {end_lit}]"),
                        message=(
                            "Ungültige Zeitspanne: edm:begin "
                            f"({begin_lit}) liegt zeitlich nach edm:end ({end_lit})."
                        ),
                    )

    # 2) Datums- und Intervall-Literale (typisierte XSD-Daten sowie Datums-Properties)
    for s, p, o in data_graph:
        if not isinstance(o, Literal) or p in {EDM.begin, EDM.end}:
            continue
        path_node = p if isinstance(p, URIRef) else None

        if o.datatype in _XSD_DATE_DATATYPES:
            parsed = _parse_iso_solr_date(str(o), datatype=o.datatype, allow_wildcard=False)
            if parsed is None:
                _add_issue(
                    severity=SH.Violation,
                    source_shape=TIMESPAN_DATE_FORMAT_SHAPE,
                    constraint_component=INVALID_DATE_CONSTRAINT,
                    focus_node=s,
                    result_path=path_node,
                    value=o,
                    message=f"Ungültiges Datumsformat für {o.datatype}: {o}",
                )
            else:
                _check_plausible_year(parsed, s, path_node, o, str(p))
            continue

        if p not in _DATE_LITERAL_PROPERTIES:
            continue
        if o.datatype is not None and o.datatype != XSD.string:
            continue

        raw = str(o).strip()
        solr_match = _SOLR_RANGE_RE.match(raw)
        underscore_bounds = None if solr_match else _is_fiddk_underscore_interval(raw)
        if solr_match or underscore_bounds:
            left_str, right_str = (
                (solr_match.group(1), solr_match.group(2))
                if solr_match
                else underscore_bounds
            )
            left_parsed = _parse_iso_solr_date(left_str, allow_wildcard=True)
            right_parsed = _parse_iso_solr_date(right_str, allow_wildcard=True)
            if left_parsed is None or right_parsed is None:
                _add_issue(
                    severity=SH.Violation,
                    source_shape=TIMESPAN_DATE_FORMAT_SHAPE,
                    constraint_component=INVALID_DATE_CONSTRAINT,
                    focus_node=s,
                    result_path=path_node,
                    value=o,
                    message=f"Ungültiges Datumsformat im Intervall: {o}",
                )
                continue

            _check_plausible_year(left_parsed, s, path_node, o, str(p))
            _check_plausible_year(right_parsed, s, path_node, o, str(p))
            if (
                not left_parsed.is_wildcard
                and not right_parsed.is_wildcard
                and left_parsed.start_us is not None
                and right_parsed.end_us is not None
                and left_parsed.start_us > right_parsed.end_us
            ):
                _add_issue(
                    severity=SH.Violation,
                    source_shape=TIMESPAN_DATE_ORDER_SHAPE,
                    constraint_component=INVALID_DATE_RANGE_CONSTRAINT,
                    focus_node=s,
                    result_path=path_node,
                    value=o,
                    message=(
                        "Ungültiges Datumsintervall: Startdatum "
                        f"({left_str}) liegt zeitlich nach Enddatum ({right_str})."
                    ),
                )
            continue

        if _ISO_FULL_DATE_LOOKALIKE_RE.match(raw):
            parsed = _parse_iso_solr_date(raw, allow_wildcard=False)
            if parsed is None:
                _add_issue(
                    severity=SH.Violation,
                    source_shape=TIMESPAN_DATE_FORMAT_SHAPE,
                    constraint_component=INVALID_DATE_CONSTRAINT,
                    focus_node=s,
                    result_path=path_node,
                    value=o,
                    message=f"Ungültiges ISO-Datumsformat: {o}",
                )
            else:
                _check_plausible_year(parsed, s, path_node, o, str(p))

    issues.sort(
        key=lambda item: (
            str(item.severity),
            str(item.source_shape),
            str(item.focus_node),
            str(item.result_path) if item.result_path is not None else "",
            str(item.value),
        )
    )
    return issues


def _format_qname(uri: URIRef, graph: Graph) -> str:
    if not _has_invalid_uri_chars(str(uri)):
        try:
            return graph.namespace_manager.qname(str(uri))
        except Exception:
            return str(uri)
    return str(uri)


def _format_custom_issue_text(issue: _CustomValidationIssue, graph: Graph) -> str:
    component_str = str(issue.constraint_component)
    component_name = component_str.rsplit("#", 1)[-1].rsplit("/", 1)[-1]
    is_violation = issue.severity == SH.Violation
    header_prefix = "Constraint Violation" if is_violation else "Validation Result"
    severity_label = "sh:Violation" if is_violation else "sh:Warning"
    shape_label = _format_qname(issue.source_shape, graph)

    lines = [
        f"{header_prefix} in {component_name} ({component_str}):",
        f"\tSeverity: {severity_label}",
        f"\tSource Shape: {shape_label}",
        f"\tFocus Node: {issue.focus_node}",
    ]
    if issue.result_path is not None:
        lines.append(f"\tResult Path: {_format_qname(issue.result_path, graph)}")
    lines.append(f"\tValue Node: {issue.value}")
    lines.append(f"\tMessage: {issue.message}")
    return "\n".join(lines) + "\n"


def _append_custom_results(
    results_graph: Graph,
    results_text: str,
    issues: list[_CustomValidationIssue],
    allow_warnings: bool = True,
) -> tuple[bool | None, str]:
    if not issues:
        return None, results_text

    results_graph.bind("fiddk-sh", FIDDK_SH, override=False)
    results_graph.bind("edm", EDM, override=False)
    results_graph.bind("dcterms", DCTERMS, override=False)
    results_graph.bind("dc", DC, override=False)
    results_graph.bind("rdau", RDAU, override=False)

    report_node = next(results_graph.subjects(RDF.type, SH.ValidationReport), None)
    if report_node is None:
        report_node = BNode()
        results_graph.add((report_node, RDF.type, SH.ValidationReport))

    causes_failure = any(
        issue.severity == SH.Violation or not allow_warnings for issue in issues
    )
    if causes_failure:
        results_graph.set((report_node, SH.conforms, Literal(False)))

    for issue in issues:
        res_node = BNode()
        results_graph.add((report_node, SH.result, res_node))
        results_graph.add((res_node, RDF.type, SH.ValidationResult))
        results_graph.add((res_node, SH.resultSeverity, issue.severity))
        results_graph.add((res_node, SH.sourceShape, issue.source_shape))
        results_graph.add((res_node, SH.sourceConstraintComponent, issue.constraint_component))
        results_graph.add((res_node, SH.focusNode, issue.focus_node))
        if issue.result_path is not None:
            results_graph.add((res_node, SH.resultPath, issue.result_path))
        results_graph.add((res_node, SH.value, issue.value))
        results_graph.add((res_node, SH.resultMessage, Literal(issue.message)))

    updated_text = results_text
    if causes_failure:
        updated_text = re.sub(r"(?m)^Conforms:\s*True$", "Conforms: False", updated_text)

    issue_blocks = "".join(_format_custom_issue_text(issue, results_graph) for issue in issues)
    match = re.search(r"(?m)^Results\s*\((\d+)\):", updated_text)
    if match:
        new_count = int(match.group(1)) + len(issues)
        updated_text = (
            updated_text[: match.start()]
            + f"Results ({new_count}):"
            + updated_text[match.end() :]
        )
        if not updated_text.endswith("\n"):
            updated_text += "\n"
        updated_text += issue_blocks
    else:
        if not updated_text.endswith("\n"):
            updated_text += "\n"
        updated_text += f"Results ({len(issues)}):\n{issue_blocks}"
    return (False if causes_failure else None), updated_text


def validate(
    data_path: Pathish,
    shacl_path: Pathish | None = None,
    data_format: str | None = None,
    shacl_format: str | None = None,
    inference: str = "none",
    advanced: bool = False,
    debug: bool = False,
    allow_warnings: bool = True,
) -> tuple[bool, Graph, str]:
    data_graph = Graph()
    data_graph.parse(str(data_path), format=_resolve_format(data_path, data_format))

    shacl_graph = _load_shapes_graph(shacl_path=shacl_path, shacl_format=shacl_format)

    conforms, results_graph, results_text = shacl_validate(
        data_graph=data_graph,
        shacl_graph=shacl_graph,
        inference=inference,
        advanced=advanced,
        debug=debug,
        allow_warnings=allow_warnings,
    )
    conforms_bool = bool(conforms)
    results_text_str = str(results_text)

    custom_issues = [
        *_find_invalid_uri_issues(data_graph),
        *_find_date_issues(data_graph),
    ]
    if custom_issues:
        override_conforms, results_text_str = _append_custom_results(
            results_graph,
            results_text_str,
            custom_issues,
            allow_warnings=allow_warnings,
        )
        if override_conforms is False:
            conforms_bool = False

    return conforms_bool, results_graph, results_text_str


def validate_to_files(
    data_path: Pathish,
    shacl_path: Pathish | None,
    report_path: Pathish,
    data_format: str | None = None,
    shacl_format: str | None = None,
    report_format: str | None = None,
    inference: str = "none",
    advanced: bool = False,
    debug: bool = False,
    write_text_report: bool = True,
    allow_warnings: bool = True,
) -> bool:
    conforms, results_graph, results_text = validate(
        data_path=data_path,
        shacl_path=shacl_path,
        data_format=data_format,
        shacl_format=shacl_format,
        inference=inference,
        advanced=advanced,
        debug=debug,
        allow_warnings=allow_warnings,
    )
    report_path = Path(report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if write_text_report:
        report_path.with_suffix(".txt").write_text(results_text, encoding="utf-8")
    fmt = report_format or _resolve_format(report_path, None) or "turtle"
    serialized = _serialize_results_graph(results_graph, fmt)
    report_path.write_text(serialized, encoding="utf-8")
    return conforms
