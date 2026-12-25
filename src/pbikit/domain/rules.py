"""The immutable TMDL and model validation rule registry."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from pbikit.domain.dax import is_effectively_empty_dax
from pbikit.domain.diagnostics import DetailValue, Diagnostic, order_diagnostics
from pbikit.domain.document import NodeKind
from pbikit.domain.documents import ROOT_FILE_NAMES
from pbikit.domain.filenames import is_safe_filename
from pbikit.domain.refs import canonical_ref_kind, ref_declaration_keywords, ref_kind_display
from pbikit.domain.values import (
    DocumentId,
    QualifiedName,
    Severity,
    SourceRef,
    parse_qualified_name,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from pbikit.domain.document import TmdlDocument, TmdlNode
    from pbikit.domain.snapshot import Snapshot

__all__ = ["RULES", "Rule", "validate_snapshot"]

_FILE_BACKED_KEYWORDS = frozenset(
    {
        "table",
        "role",
        "perspective",
        "culture",
        "cultureinfo",
        "expression",
        "function",
        "datasource",
        "querygroup",
    }
)
_PROPERTY_NODE_KINDS = frozenset({NodeKind.PROPERTY, NodeKind.FLAG})
_CROSS_DOCUMENT_RULE_IDS = frozenset(
    {
        "model.duplicate-child",
        "model.missing-ref-target",
        "relationship.missing-endpoint",
        "column.missing-sort-target",
        "model.dangling-ref",
        "model.orphan-file",
    }
)


@dataclass(frozen=True, slots=True)
class Rule:
    """One typed, registered validation check over a snapshot."""

    id: str
    severity: Severity
    check: Callable[[Snapshot], tuple[Diagnostic, ...]]


@dataclass(frozen=True, slots=True)
class _DeclarationSite:
    node: TmdlNode
    document: TmdlDocument
    ancestors: tuple[TmdlNode, ...]
    path_key: tuple[tuple[str, str], ...]


def _kind(node: TmdlNode) -> str:
    return (node.keyword or "").casefold()


def _name(node: TmdlNode) -> str:
    return node.name.value if node.name is not None else ""


def _name_key(node: TmdlNode) -> str:
    return node.name.key if node.name is not None else ""


def _label(kind: str, name: str) -> str:
    if name == "":
        return kind
    return f"{kind} '{name}'"


def _property_value(node: TmdlNode) -> str | None:
    if node.value is not None:
        return node.value
    if node.expression is not None:
        return node.expression.value
    return None


_SITE_CACHE: ContextVar[tuple[int, tuple[_DeclarationSite, ...]] | None] = ContextVar(
    "pbikit_rule_sites",
    default=None,
)


def _declaration_sites(snapshot: Snapshot) -> tuple[_DeclarationSite, ...]:
    cached = _SITE_CACHE.get()
    if cached is not None and cached[0] == id(snapshot):
        return cached[1]
    return tuple(_iter_declaration_sites(snapshot))


def _iter_declaration_sites(snapshot: Snapshot) -> Iterator[_DeclarationSite]:
    for document in snapshot.documents:
        stack: list[tuple[TmdlNode, tuple[TmdlNode, ...], tuple[tuple[str, str], ...]]] = [
            (root, (), ()) for root in reversed(document.nodes)
        ]
        while stack:
            node, ancestors, path_key = stack.pop()
            if node.kind is NodeKind.DECLARATION:
                key = (_kind(node), _name_key(node))
                current_path = (*path_key, key)
                yield _DeclarationSite(
                    node=node,
                    document=document,
                    ancestors=ancestors,
                    path_key=current_path,
                )
                child_ancestors = (*ancestors, node)
                stack.extend(
                    (child, child_ancestors, current_path) for child in reversed(node.children)
                )
                continue
            stack.extend((child, ancestors, path_key) for child in reversed(node.children))


def _group_declarations(
    snapshot: Snapshot,
) -> dict[tuple[tuple[str, str], ...], list[_DeclarationSite]]:
    grouped: dict[tuple[tuple[str, str], ...], list[_DeclarationSite]] = {}
    for site in _declaration_sites(snapshot):
        grouped.setdefault(site.path_key, []).append(site)
    return grouped


def _iter_root_declarations(snapshot: Snapshot) -> Iterator[tuple[TmdlDocument, TmdlNode]]:
    for site in _declaration_sites(snapshot):
        if not site.ancestors:
            yield site.document, site.node


def _iter_model_refs(snapshot: Snapshot) -> Iterator[TmdlNode]:
    for document in snapshot.documents:
        if document.document_id.value.casefold() != "model.tmdl":
            continue
        for root in document.nodes:
            for node in root.walk():
                if node.kind is NodeKind.REF:
                    yield node


def _ref_kind_key(raw: str) -> str:
    folded = raw.casefold()
    if folded in {"culture", "cultureinfo"}:
        return "cultureinfo"
    canonical = canonical_ref_kind(raw)
    return canonical.casefold() if canonical is not None else folded


def _ref_identity(node: TmdlNode) -> tuple[str, str] | None:
    if node.ref_kind is None or node.ref_name is None:
        return None
    return _ref_kind_key(node.ref_kind), node.ref_name.key


def _diagnostic(  # noqa: PLR0913
    *,
    diagnostic_id: str,
    severity: Severity,
    message: str,
    hint: str,
    source: SourceRef | None = None,
    related: tuple[SourceRef, ...] = (),
    details: tuple[tuple[str, DetailValue], ...] = (),
) -> Diagnostic:
    return Diagnostic(
        id=diagnostic_id,
        severity=severity,
        message=message,
        hint=hint,
        source=source,
        details=details,
        related_sources=related,
    )


def _related_details(source: SourceRef) -> tuple[tuple[str, DetailValue], ...]:
    return (
        ("first_file", str(source.document)),
        ("first_start_offset", source.start),
        ("first_end_offset", source.end),
        ("first_start_line", source.start_line),
        ("first_start_column", source.start_column),
        ("first_end_line", source.end_line),
        ("first_end_column", source.end_column),
    )


def _check_duplicate_declaration(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    diagnostics: list[Diagnostic] = []
    for path_key, sites in _group_declarations(snapshot).items():
        if len(path_key) != 1:
            continue
        by_document: dict[str, list[_DeclarationSite]] = {}
        for site in sites:
            by_document.setdefault(site.document.document_id.value, []).append(site)
        for document_sites in by_document.values():
            first = document_sites[0]
            for duplicate in document_sites[1:]:
                kind, name = path_key[0]
                label = _label(kind, _name(duplicate.node) or name)
                diagnostics.append(
                    _diagnostic(
                        diagnostic_id="model.duplicate-declaration",
                        severity=Severity.ERROR,
                        message=(
                            f"Declaration of {label} appears more than once in the same document."
                        ),
                        hint=(
                            "Keep each declaration once per document; move partial declarations "
                            "to a separate document."
                        ),
                        source=duplicate.node.span,
                        related=(first.node.span,),
                        details=_related_details(first.node.span),
                    )
                )
    return tuple(diagnostics)


def _check_duplicate_child(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    diagnostics: list[Diagnostic] = []
    grouped = _group_declarations(snapshot)
    for path_key, sites in grouped.items():
        if len(path_key) <= 1 or len(sites) <= 1:
            continue
        parent_sites = grouped.get(path_key[:-1], [])
        parent_documents = [site.document.document_id.value for site in parent_sites]
        if len(set(parent_documents)) != len(parent_documents):
            continue
        first = sites[0]
        parent_kind, parent_key = path_key[-2]
        parent_node = first.ancestors[-1] if first.ancestors else None
        parent_name = _name(parent_node) if parent_node is not None else parent_key
        child_kind, child_key = path_key[-1]
        child_name = _name(first.node) or child_key
        parent_label = _label(parent_kind, parent_name)
        child_label = _label(child_kind, child_name)
        diagnostics.extend(
            _diagnostic(
                diagnostic_id="model.duplicate-child",
                severity=Severity.ERROR,
                message=f"Duplicate declaration of {child_label} in {parent_label}.",
                hint=(
                    "Each child object may be declared only once in a scope; remove the "
                    "duplicate declaration."
                ),
                source=duplicate.node.span,
                related=(first.node.span,),
                details=_related_details(first.node.span),
            )
            for duplicate in sites[1:]
        )
    return tuple(diagnostics)


def _duplicate_property_diagnostics(
    sites: list[_DeclarationSite],
) -> list[Diagnostic]:
    first_by_key: dict[str, TmdlNode] = {}
    diagnostics: list[Diagnostic] = []
    kind, name_key = sites[0].path_key[-1]
    object_name = _name(sites[0].node) or name_key
    object_label = _label(kind, object_name)
    for site in sites:
        for child in site.node.children:
            if child.kind not in _PROPERTY_NODE_KINDS:
                continue
            key = (child.property_key or "").casefold()
            existing = first_by_key.get(key)
            if existing is None:
                first_by_key[key] = child
                continue
            display_key = existing.property_key or child.property_key or key
            diagnostics.append(
                _diagnostic(
                    diagnostic_id="tmdl.duplicate-property",
                    severity=Severity.ERROR,
                    message=(
                        f"Property '{display_key}' is declared more than once in {object_label}."
                    ),
                    hint="Remove the duplicate property so each property appears once per object.",
                    source=child.span,
                    related=(existing.span,),
                    details=_related_details(existing.span),
                )
            )
    return diagnostics


def _check_duplicate_property(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    diagnostics: list[Diagnostic] = []
    grouped = _group_declarations(snapshot)
    for path_key, sites in grouped.items():
        document_ids = [site.document.document_id.value for site in sites]
        if len(set(document_ids)) != len(document_ids):
            continue
        if len(sites) > 1 and len(path_key) > 1:
            continue
        diagnostics.extend(_duplicate_property_diagnostics(sites))
    for document in snapshot.documents:
        for root in document.nodes:
            for node in root.walk():
                if node.kind is not NodeKind.OPAQUE:
                    continue
                diagnostics.extend(_duplicate_opaque_properties(node))
    return tuple(diagnostics)


def _duplicate_opaque_properties(node: TmdlNode) -> list[Diagnostic]:
    first_by_key: dict[str, TmdlNode] = {}
    diagnostics: list[Diagnostic] = []
    construct = node.keyword_raw or "opaque"
    for child in node.children:
        if child.kind not in _PROPERTY_NODE_KINDS:
            continue
        key = (child.property_key or "").casefold()
        existing = first_by_key.get(key)
        if existing is None:
            first_by_key[key] = child
            continue
        display_key = existing.property_key or child.property_key or key
        diagnostics.append(
            _diagnostic(
                diagnostic_id="tmdl.duplicate-property",
                severity=Severity.ERROR,
                message=(
                    f"Property '{display_key}' is declared more than once in opaque construct "
                    f"'{construct}'."
                ),
                hint="Remove the duplicate property so each property appears once per object.",
                source=child.span,
                related=(existing.span,),
                details=_related_details(existing.span),
            )
        )
    return diagnostics


def _check_duplicate_ref(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    diagnostics: list[Diagnostic] = []
    seen: dict[tuple[str, str], TmdlNode] = {}
    for ref_node in _iter_model_refs(snapshot):
        identity = _ref_identity(ref_node)
        if identity is None:
            continue
        existing = seen.get(identity)
        if existing is None:
            seen[identity] = ref_node
            continue
        kind_display = ref_node.ref_kind or identity[0]
        name_display = ref_node.ref_name.value if ref_node.ref_name is not None else identity[1]
        diagnostics.append(
            _diagnostic(
                diagnostic_id="model.duplicate-ref",
                severity=Severity.ERROR,
                message=(
                    f"Reference to {kind_display} '{name_display}' is declared more than once "
                    "in model.tmdl."
                ),
                hint="Remove the duplicate ref line; each object may be referenced once.",
                source=ref_node.span,
                related=(existing.span,),
                details=_related_details(existing.span),
            )
        )
    return tuple(diagnostics)


def _check_dangling_ref(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    diagnostics: list[Diagnostic] = []
    declarations = list(_iter_root_declarations(snapshot))
    for ref_node in _iter_model_refs(snapshot):
        identity = _ref_identity(ref_node)
        if identity is None or ref_node.ref_kind is None or ref_node.ref_name is None:
            continue
        keywords = ref_declaration_keywords(ref_node.ref_kind)
        target_name_key = identity[1]
        found = any(
            _kind(node) in keywords and _name_key(node) == target_name_key
            for _, node in declarations
        )
        if found:
            continue
        diagnostics.append(
            _diagnostic(
                diagnostic_id="model.dangling-ref",
                severity=Severity.WARNING,
                message=(
                    f"Reference to {ref_node.ref_kind} '{ref_node.ref_name.value}' has no "
                    "matching declaration."
                ),
                hint="Declare the referenced object or remove the ref line from model.tmdl.",
                source=ref_node.span,
            )
        )
    return tuple(diagnostics)


def _is_referenced(ref_nodes: tuple[TmdlNode, ...], kind: str, name_key: str) -> bool:
    for ref_node in ref_nodes:
        if ref_node.ref_kind is None or ref_node.ref_name is None:
            continue
        if kind not in ref_declaration_keywords(ref_node.ref_kind):
            continue
        if ref_node.ref_name.key == name_key:
            return True
    return False


def _check_orphan_file(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    diagnostics: list[Diagnostic] = []
    ref_nodes = tuple(_iter_model_refs(snapshot))
    for document, node in _iter_root_declarations(snapshot):
        if document.document_id.value.casefold() in ROOT_FILE_NAMES:
            continue
        kind = _kind(node)
        if kind not in _FILE_BACKED_KEYWORDS or node.name is None:
            continue
        if _is_referenced(ref_nodes, kind, node.name.key):
            continue
        ref_kind = ref_kind_display(kind)
        diagnostics.append(
            _diagnostic(
                diagnostic_id="model.orphan-file",
                severity=Severity.WARNING,
                message=(
                    f"Document declares {_label(kind, node.name.value)} without a matching "
                    "ref in model.tmdl."
                ),
                hint=(
                    f"Add 'ref {ref_kind} {node.name.value}' to model.tmdl or remove the "
                    "unreferenced document."
                ),
                source=node.span,
            )
        )
    return tuple(diagnostics)


def _check_ambiguous_relationship_file(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    present = {document.document_id.value.casefold(): document for document in snapshot.documents}
    if "relationships.tmdl" not in present or "relationship.tmdl" not in present:
        return ()
    conflicting = present["relationship.tmdl"]
    source = conflicting.nodes[0].span if conflicting.nodes else _document_anchor(conflicting)
    return (
        _diagnostic(
            diagnostic_id="model.ambiguous-relationship-file",
            severity=Severity.ERROR,
            message="Both 'relationships.tmdl' and 'relationship.tmdl' exist.",
            hint="Keep a single relationship document and remove the duplicate file.",
            source=source,
        ),
    )


def _document_anchor(document: TmdlDocument) -> SourceRef:
    return SourceRef(
        document=document.document_id,
        start=0,
        end=0,
        start_line=1,
        start_column=1,
        end_line=1,
        end_column=1,
    )


def _check_unsafe_filename(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    diagnostics: list[Diagnostic] = []
    for _, node in _iter_root_declarations(snapshot):
        if _kind(node) not in _FILE_BACKED_KEYWORDS or node.name is None:
            continue
        if is_safe_filename(node.name.value):
            continue
        diagnostics.append(
            _diagnostic(
                diagnostic_id="model.unsafe-filename",
                severity=Severity.ERROR,
                message=(
                    f"Object name '{node.name.value}' is not safe as a cross-platform filename."
                ),
                hint=(
                    "Rename the object to a safe filename without path separators, reserved "
                    "characters, trailing dots or spaces, or Windows device names."
                ),
                source=node.span,
            )
        )
    return tuple(diagnostics)


def _check_missing_ref_target(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    diagnostics: list[Diagnostic] = []
    for site in _declaration_sites(snapshot):
        if _kind(site.node) != "level":
            continue
        table_node = next(
            (ancestor for ancestor in reversed(site.ancestors) if _kind(ancestor) == "table"),
            None,
        )
        if table_node is None or table_node.name is None:
            continue
        prop = site.node.find_property("column")
        level_name = _name(site.node)
        if prop is None:
            diagnostics.append(
                _diagnostic(
                    diagnostic_id="model.missing-ref-target",
                    severity=Severity.ERROR,
                    message=f"Level '{level_name}' is missing its column reference.",
                    hint="Add 'column: <column name>' to the level.",
                    source=site.node.span,
                )
            )
            continue
        raw = _property_value(prop)
        target = (
            parse_qualified_name(raw, default_table=table_node.name) if raw is not None else None
        )
        if target is None:
            diagnostics.append(
                _diagnostic(
                    diagnostic_id="model.missing-ref-target",
                    severity=Severity.ERROR,
                    message=f"Level '{level_name}' has invalid column reference '{raw or ''}'.",
                    hint="Point the level at an existing column in its table.",
                    source=prop.span,
                )
            )
            continue
        target_table = snapshot.table(target.table)
        if target_table is None or target_table.column(target.name) is None:
            diagnostics.append(
                _diagnostic(
                    diagnostic_id="model.missing-ref-target",
                    severity=Severity.ERROR,
                    message=f"Level '{level_name}' references missing column '{raw}'.",
                    hint="Point the level at an existing column in its table.",
                    source=prop.span,
                )
            )
    return tuple(diagnostics)


def _endpoint_value(node: TmdlNode, key: str) -> tuple[TmdlNode | None, str | None]:
    prop = node.find_property(key)
    if prop is None:
        return None, None
    return prop, _property_value(prop)


def _check_relationship_missing_endpoint(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    diagnostics: list[Diagnostic] = []
    for _, node in _iter_root_declarations(snapshot):
        if _kind(node) != "relationship":
            continue
        for endpoint in ("fromColumn", "toColumn"):
            diagnostics.extend(_relationship_endpoint_diagnostic(snapshot, node, endpoint))
    return tuple(diagnostics)


def _relationship_endpoint_diagnostic(
    snapshot: Snapshot,
    node: TmdlNode,
    endpoint: str,
) -> list[Diagnostic]:
    prop, raw = _endpoint_value(node, endpoint)
    if prop is None:
        return [
            _diagnostic(
                diagnostic_id="relationship.missing-endpoint",
                severity=Severity.ERROR,
                message=f"Relationship is missing a {endpoint} endpoint.",
                hint=f"Add '{endpoint}: Table.Column' to the relationship.",
                source=node.span,
            )
        ]
    if raw is None or raw.strip() == "":
        return [
            _diagnostic(
                diagnostic_id="relationship.missing-endpoint",
                severity=Severity.ERROR,
                message=f"Relationship {endpoint} endpoint is empty.",
                hint=f"Add '{endpoint}: Table.Column' to the relationship.",
                source=prop.span,
            )
        ]
    target = parse_qualified_name(raw)
    if target is None:
        return [
            _diagnostic(
                diagnostic_id="relationship.missing-endpoint",
                severity=Severity.ERROR,
                message=(
                    f"Relationship {endpoint} endpoint '{raw}' is not a valid Table.Column "
                    "reference."
                ),
                hint="Point the relationship endpoint at an existing table and column.",
                source=prop.span,
            )
        ]
    table = snapshot.table(target.table)
    if table is None:
        return [
            _diagnostic(
                diagnostic_id="relationship.missing-endpoint",
                severity=Severity.ERROR,
                message=(
                    f"Relationship {endpoint} endpoint '{target}' references missing table "
                    f"'{target.table.value}'."
                ),
                hint="Point the relationship endpoint at an existing table and column.",
                source=prop.span,
            )
        ]
    if table.column(target.name) is None:
        return [
            _diagnostic(
                diagnostic_id="relationship.missing-endpoint",
                severity=Severity.ERROR,
                message=(
                    f"Relationship {endpoint} endpoint '{target}' references missing column "
                    f"'{target.name.value}' in table '{target.table.value}'."
                ),
                hint="Point the relationship endpoint at an existing table and column.",
                source=prop.span,
            )
        ]
    return []


def _relationship_pair(node: TmdlNode) -> tuple[QualifiedName, QualifiedName] | None:
    _, from_raw = _endpoint_value(node, "fromColumn")
    _, to_raw = _endpoint_value(node, "toColumn")
    if from_raw is None or to_raw is None:
        return None
    from_target = parse_qualified_name(from_raw)
    to_target = parse_qualified_name(to_raw)
    if from_target is None or to_target is None:
        return None
    return from_target, to_target


def _check_relationship_duplicate(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    diagnostics: list[Diagnostic] = []
    seen: dict[tuple[str, str, str, str], TmdlNode] = {}
    for _, node in _iter_root_declarations(snapshot):
        if _kind(node) != "relationship":
            continue
        pair = _relationship_pair(node)
        if pair is None:
            continue
        from_target, to_target = pair
        key = (
            from_target.table.key,
            from_target.name.key,
            to_target.table.key,
            to_target.name.key,
        )
        existing = seen.get(key)
        if existing is None:
            seen[key] = node
            continue
        diagnostics.append(
            _diagnostic(
                diagnostic_id="relationship.duplicate",
                severity=Severity.ERROR,
                message=(
                    f"Relationship duplicates the endpoint pair '{from_target}' -> '{to_target}'."
                ),
                hint="Keep only one relationship for each ordered endpoint pair.",
                source=node.span,
                related=(existing.span,),
                details=_related_details(existing.span),
            )
        )
    return tuple(diagnostics)


def _check_column_missing_sort_target(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    diagnostics: list[Diagnostic] = []
    for site in _declaration_sites(snapshot):
        if _kind(site.node) != "column":
            continue
        table_node = next(
            (ancestor for ancestor in reversed(site.ancestors) if _kind(ancestor) == "table"),
            None,
        )
        if table_node is None or table_node.name is None:
            continue
        prop = site.node.find_property("sortByColumn")
        if prop is None:
            continue
        raw = _property_value(prop)
        column_label = f"{table_node.name.value}.{_name(site.node)}"
        target = (
            parse_qualified_name(raw, default_table=table_node.name)
            if raw is not None and raw.strip() != ""
            else None
        )
        if target is None:
            diagnostics.append(
                _diagnostic(
                    diagnostic_id="column.missing-sort-target",
                    severity=Severity.ERROR,
                    message=(
                        f"Column '{column_label}' has invalid sortByColumn reference '{raw or ''}'."
                    ),
                    hint="Use 'Table.Column' pointing at an existing column.",
                    source=prop.span,
                )
            )
            continue
        target_table = snapshot.table(target.table)
        if target_table is None or target_table.column(target.name) is None:
            diagnostics.append(
                _diagnostic(
                    diagnostic_id="column.missing-sort-target",
                    severity=Severity.ERROR,
                    message=(
                        f"Column '{column_label}' sortByColumn target '{target}' does not exist."
                    ),
                    hint="Point sortByColumn at an existing column in the model or remove it.",
                    source=prop.span,
                )
            )
    return tuple(diagnostics)


def _check_measure_missing_table(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    diagnostics: list[Diagnostic] = []
    for site in _declaration_sites(snapshot):
        if _kind(site.node) != "measure":
            continue
        if any(_kind(ancestor) == "table" for ancestor in site.ancestors):
            continue
        measure_name = _name(site.node)
        diagnostics.append(
            _diagnostic(
                diagnostic_id="measure.missing-table",
                severity=Severity.ERROR,
                message=f"Measure '{measure_name}' is not declared inside a table.",
                hint="Move the measure under an existing table declaration.",
                source=site.node.span,
            )
        )
    return tuple(diagnostics)


def _check_table_no_columns(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    return tuple(
        _diagnostic(
            diagnostic_id="table.no-columns",
            severity=Severity.WARNING,
            message=f"Table '{table.name.value}' has no columns.",
            hint="Add at least one column to the table.",
            source=table.source,
        )
        for table in snapshot.tables
        if not table.columns
    )


def _check_measure_empty_expression(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
    diagnostics: list[Diagnostic] = []
    for table in snapshot.tables:
        for measure in table.measures:
            if measure.expression is not None and not is_effectively_empty_dax(
                measure.expression.value
            ):
                continue
            diagnostics.append(
                _diagnostic(
                    diagnostic_id="measure.empty-expression",
                    severity=Severity.WARNING,
                    message=f"Measure '{measure.name.value}' has an empty expression.",
                    hint="Add a DAX expression to the measure.",
                    source=measure.source,
                )
            )
    return tuple(diagnostics)


RULES: tuple[Rule, ...] = (
    Rule(id="tmdl.duplicate-property", severity=Severity.ERROR, check=_check_duplicate_property),
    Rule(
        id="model.duplicate-declaration",
        severity=Severity.ERROR,
        check=_check_duplicate_declaration,
    ),
    Rule(id="model.duplicate-child", severity=Severity.ERROR, check=_check_duplicate_child),
    Rule(id="model.duplicate-ref", severity=Severity.ERROR, check=_check_duplicate_ref),
    Rule(
        id="model.missing-ref-target",
        severity=Severity.ERROR,
        check=_check_missing_ref_target,
    ),
    Rule(
        id="model.ambiguous-relationship-file",
        severity=Severity.ERROR,
        check=_check_ambiguous_relationship_file,
    ),
    Rule(id="model.unsafe-filename", severity=Severity.ERROR, check=_check_unsafe_filename),
    Rule(
        id="relationship.missing-endpoint",
        severity=Severity.ERROR,
        check=_check_relationship_missing_endpoint,
    ),
    Rule(id="relationship.duplicate", severity=Severity.ERROR, check=_check_relationship_duplicate),
    Rule(
        id="column.missing-sort-target",
        severity=Severity.ERROR,
        check=_check_column_missing_sort_target,
    ),
    Rule(id="measure.missing-table", severity=Severity.ERROR, check=_check_measure_missing_table),
    Rule(id="model.dangling-ref", severity=Severity.WARNING, check=_check_dangling_ref),
    Rule(id="model.orphan-file", severity=Severity.WARNING, check=_check_orphan_file),
    Rule(id="table.no-columns", severity=Severity.WARNING, check=_check_table_no_columns),
    Rule(
        id="measure.empty-expression",
        severity=Severity.WARNING,
        check=_check_measure_empty_expression,
    ),
)


def validate_snapshot(
    snapshot: Snapshot,
    *,
    suppressed_documents: frozenset[DocumentId] = frozenset(),
) -> tuple[Diagnostic, ...]:
    """Run registered rules, stamping ids/severities, and return ordered diagnostics."""
    token = _SITE_CACHE.set((id(snapshot), tuple(_iter_declaration_sites(snapshot))))
    try:
        return _run_rules(snapshot, suppressed_documents)
    finally:
        _SITE_CACHE.reset(token)


def _run_rules(
    snapshot: Snapshot,
    suppressed_documents: frozenset[DocumentId],
) -> tuple[Diagnostic, ...]:
    collected: list[Diagnostic] = []
    for rule in RULES:
        if suppressed_documents and rule.id in _CROSS_DOCUMENT_RULE_IDS:
            continue
        for diagnostic in rule.check(snapshot):
            if (
                suppressed_documents
                and diagnostic.source is not None
                and diagnostic.source.document in suppressed_documents
            ):
                continue
            collected.append(replace(diagnostic, id=rule.id, severity=rule.severity))
    return order_diagnostics(collected, snapshot.document_ids)
