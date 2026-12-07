from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any

from pyshacl import validate as shacl_validate
from rdflib import BNode, Graph, Namespace, URIRef
from rdflib.namespace import RDF
from rdflib.term import Node
from rdflib.util import guess_format as rdflib_guess_format

Pathish = str | Path
SH = Namespace("http://www.w3.org/ns/shacl#")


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


def validate(
    data_path: Pathish,
    shacl_path: Pathish | None = None,
    data_format: str | None = None,
    shacl_format: str | None = None,
    inference: str = "none",
    advanced: bool = False,
    debug: bool = False,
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
    )
    return bool(conforms), results_graph, str(results_text)


def validate_to_files(
    data_path: Pathish,
    shacl_path: Pathish,
    report_path: Pathish,
    data_format: str | None = None,
    shacl_format: str | None = None,
    report_format: str | None = None,
    inference: str = "none",
    advanced: bool = False,
    debug: bool = False,
    write_text_report: bool = True,
) -> bool:
    conforms, results_graph, results_text = validate(
        data_path=data_path,
        shacl_path=shacl_path,
        data_format=data_format,
        shacl_format=shacl_format,
        inference=inference,
        advanced=advanced,
        debug=debug,
    )
    report_path = Path(report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    fmt = report_format or _resolve_format(report_path, None) or "turtle"
    serialized = results_graph.serialize(format=fmt)
    if isinstance(serialized, bytes):
        serialized = serialized.decode("utf-8")
    report_path.write_text(serialized, encoding="utf-8")
    if write_text_report:
        Path(report_path).with_suffix(".txt").write_text(results_text, encoding="utf-8")
    return conforms
