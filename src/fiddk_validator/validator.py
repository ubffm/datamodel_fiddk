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
from rdflib.namespace import RDF
from rdflib.term import Node
from rdflib.util import guess_format as rdflib_guess_format

Pathish = str | Path
SH = Namespace("http://www.w3.org/ns/shacl#")
FIDDK_SH = Namespace("https://performing-arts.eu/shapes/fiddk/")
VALID_URI_SHAPE = FIDDK_SH.ValidURIShape
INVALID_URI_CONSTRAINT = FIDDK_SH.InvalidURIConstraintComponent

_INVALID_URI_CHARS = frozenset('<>" {}|\\^`')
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
class _InvalidURIIssue:
    focus_node: Node
    result_path: URIRef | None
    invalid_uri: URIRef


def _find_invalid_uri_issues(data_graph: Graph) -> list[_InvalidURIIssue]:
    issues: list[_InvalidURIIssue] = []
    seen: set[tuple[Node, URIRef | None, URIRef]] = set()

    for s, p, o in data_graph:
        if isinstance(s, URIRef) and _has_invalid_uri_chars(str(s)):
            key = (s, None, s)
            if key not in seen:
                seen.add(key)
                issues.append(_InvalidURIIssue(focus_node=s, result_path=None, invalid_uri=s))
        if isinstance(p, URIRef) and _has_invalid_uri_chars(str(p)):
            key = (s, p, p)
            if key not in seen:
                seen.add(key)
                issues.append(_InvalidURIIssue(focus_node=s, result_path=p, invalid_uri=p))
        if isinstance(o, URIRef) and _has_invalid_uri_chars(str(o)):
            path_node = p if isinstance(p, URIRef) else None
            key = (s, path_node, o)
            if key not in seen:
                seen.add(key)
                issues.append(
                    _InvalidURIIssue(focus_node=s, result_path=path_node, invalid_uri=o)
                )
        elif (
            isinstance(o, Literal)
            and o.datatype is not None
            and _has_invalid_uri_chars(str(o.datatype))
        ):
            path_node = p if isinstance(p, URIRef) else None
            key = (s, path_node, o.datatype)
            if key not in seen:
                seen.add(key)
                issues.append(
                    _InvalidURIIssue(
                        focus_node=s,
                        result_path=path_node,
                        invalid_uri=o.datatype,
                    )
                )

    issues.sort(
        key=lambda item: (
            str(item.focus_node),
            str(item.result_path) if item.result_path is not None else "",
            str(item.invalid_uri),
        )
    )
    return issues


def _format_uri_issue_text(issue: _InvalidURIIssue, graph: Graph) -> str:
    lines = [
        f"Constraint Violation in InvalidURIConstraintComponent ({INVALID_URI_CONSTRAINT}):",
        "\tSeverity: sh:Violation",
        "\tSource Shape: fiddk-sh:ValidURIShape",
        f"\tFocus Node: {issue.focus_node}",
    ]
    if issue.result_path is not None:
        if not _has_invalid_uri_chars(str(issue.result_path)):
            try:
                path_label = graph.namespace_manager.qname(str(issue.result_path))
            except Exception:
                path_label = str(issue.result_path)
        else:
            path_label = str(issue.result_path)
        lines.append(f"\tResult Path: {path_label}")
    lines.append(f"\tValue Node: {issue.invalid_uri}")
    lines.append(f"\tMessage: Ungültige URI in RDF-Daten: {issue.invalid_uri}")
    return "\n".join(lines) + "\n"


def _append_invalid_uri_results(
    results_graph: Graph,
    results_text: str,
    issues: list[_InvalidURIIssue],
) -> str:
    if not issues:
        return results_text

    results_graph.bind("fiddk-sh", FIDDK_SH, override=False)
    report_node = next(results_graph.subjects(RDF.type, SH.ValidationReport), None)
    if report_node is None:
        report_node = BNode()
        results_graph.add((report_node, RDF.type, SH.ValidationReport))
    results_graph.set((report_node, SH.conforms, Literal(False)))

    for issue in issues:
        res_node = BNode()
        results_graph.add((report_node, SH.result, res_node))
        results_graph.add((res_node, RDF.type, SH.ValidationResult))
        results_graph.add((res_node, SH.resultSeverity, SH.Violation))
        results_graph.add((res_node, SH.sourceShape, VALID_URI_SHAPE))
        results_graph.add((res_node, SH.sourceConstraintComponent, INVALID_URI_CONSTRAINT))
        results_graph.add((res_node, SH.focusNode, issue.focus_node))
        if issue.result_path is not None:
            results_graph.add((res_node, SH.resultPath, issue.result_path))
        results_graph.add((res_node, SH.value, issue.invalid_uri))
        results_graph.add(
            (
                res_node,
                SH.resultMessage,
                Literal(f"Ungültige URI in RDF-Daten: {issue.invalid_uri}"),
            )
        )

    updated_text = re.sub(r"(?m)^Conforms:\s*True$", "Conforms: False", results_text)
    issue_blocks = "".join(_format_uri_issue_text(issue, results_graph) for issue in issues)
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
    return updated_text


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

    uri_issues = _find_invalid_uri_issues(data_graph)
    if uri_issues:
        conforms_bool = False
        results_text_str = _append_invalid_uri_results(
            results_graph, results_text_str, uri_issues
        )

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
