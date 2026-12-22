"""Local TMDL ModelStore adapter: deterministic document loading and merging."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pdikit.adapters.tmdl.parser import read_tmdl
from pdikit.adapters.tmdl.snapshot_builder import build_snapshot
from pdikit.adapters.tmdl.syntax import ref_declaration_keywords
from pdikit.domain.diagnostics import Diagnostic, order_diagnostics
from pdikit.domain.document import NodeKind
from pdikit.domain.filenames import is_safe_filename
from pdikit.domain.values import DocumentId, Severity
from pdikit.errors import PdikitError
from pdikit.ports.model_store import LoadedModel, ModelLocation

if TYPE_CHECKING:
    from pathlib import Path

    from pdikit.domain.document import TmdlDocument

__all__ = ["LocalModelStore"]

_ROOT_FILE_ORDER: tuple[str, ...] = (
    "database.tmdl",
    "model.tmdl",
    "relationships.tmdl",
    "expressions.tmdl",
    "functions.tmdl",
    "dataSources.tmdl",
)


class LocalModelStore:
    """Load a local TMDL model from disk without modifying any file."""

    def load(self, location: ModelLocation) -> LoadedModel:
        """Read every definition document except TMDLScripts and build a snapshot."""
        if not location.model_file.is_file():
            raise PdikitError(
                code="model.missing-definition",
                message="The model definition is missing model.tmdl.",
                hint=(
                    "Pass --model PATH with a semantic-model folder, a definition folder, "
                    "or a model.tmdl file."
                ),
            )
        paths = _definition_documents(location.definition_dir)
        documents_by_id: dict[str, TmdlDocument] = {}
        diagnostics_by_document: list[Diagnostic] = []
        seen_document_ids: dict[str, str] = {}
        for path in paths:
            relative = path.relative_to(location.definition_dir).as_posix()
            document_id = _safe_document_id(relative)
            if document_id is None:
                diagnostics_by_document.append(
                    _unsafe_filename_diagnostic(relative, message="Document path is not safe.")
                )
                continue
            folded = document_id.value.casefold()
            if folded in seen_document_ids:
                diagnostics_by_document.append(
                    _unsafe_filename_diagnostic(
                        relative,
                        message="Document path collides case-insensitively with another document.",
                        collides_with=seen_document_ids[folded],
                    )
                )
                continue
            seen_document_ids[folded] = document_id.value
            try:
                data = path.read_bytes()
            except OSError as exc:
                raise PdikitError(
                    code="io.read-failed",
                    message="Failed to read a TMDL document.",
                    hint="Check file permissions and that the file exists.",
                    details={"document": str(document_id)},
                ) from exc
            parsed = read_tmdl(document_id, data)
            documents_by_id[document_id.value] = parsed.document
            diagnostics_by_document.extend(parsed.diagnostics)
        model_document = documents_by_id.get("model.tmdl")
        if model_document is None:
            raise PdikitError(
                code="model.missing-definition",
                message="The model definition is missing model.tmdl.",
                hint=(
                    "Pass --model PATH with a semantic-model folder, a definition folder, "
                    "or a model.tmdl file."
                ),
            )
        ordered_documents = _order_documents(documents_by_id, model_document)
        snapshot = build_snapshot(ordered_documents)
        document_ids = tuple(document.document_id for document in ordered_documents)
        diagnostics = order_diagnostics(diagnostics_by_document, document_ids)
        return LoadedModel(
            location=location,
            documents=ordered_documents,
            snapshot=snapshot,
            diagnostics=diagnostics,
        )


def _definition_documents(definition_dir: Path) -> tuple[Path, ...]:
    documents: list[Path] = []
    paths = sorted(
        definition_dir.rglob("*.tmdl"),
        key=lambda item: (item.name != "model.tmdl", item.as_posix()),
    )
    for path in paths:
        relative = path.relative_to(definition_dir)
        if any(part == "TMDLScripts" for part in relative.parts):
            continue
        if path.is_file():
            documents.append(path)
    return tuple(documents)


def _safe_document_id(relative: str) -> DocumentId | None:
    if not all(is_safe_filename(part) for part in relative.split("/")):
        return None
    try:
        return DocumentId(relative)
    except ValueError:
        return None


def _unsafe_filename_diagnostic(
    relative: str,
    *,
    message: str,
    collides_with: str | None = None,
) -> Diagnostic:
    details: list[tuple[str, str]] = [("path", relative)]
    if collides_with is not None:
        details.append(("collides_with", collides_with))
    return Diagnostic(
        id="model.unsafe-filename",
        severity=Severity.ERROR,
        message=message,
        hint="Rename the document using a safe model-relative path.",
        details=tuple(details),
    )


def _order_documents(
    documents_by_id: dict[str, TmdlDocument],
    model_document: TmdlDocument,
) -> tuple[TmdlDocument, ...]:
    ordered: list[TmdlDocument] = []
    placed: set[str] = set()
    for root_name in _ROOT_FILE_ORDER:
        document = documents_by_id.get(root_name)
        if document is not None:
            ordered.append(document)
            placed.add(root_name)
    ref_placed = _place_referenced_documents(documents_by_id, model_document, placed)
    ordered.extend(ref_placed)
    remaining = sorted(
        (document_id for document_id in documents_by_id if document_id not in placed),
        key=lambda item: item,
    )
    ordered.extend(documents_by_id[document_id] for document_id in remaining)
    return tuple(ordered)


def _place_referenced_documents(
    documents_by_id: dict[str, TmdlDocument],
    model_document: TmdlDocument,
    placed: set[str],
) -> list[TmdlDocument]:
    ordered: list[TmdlDocument] = []
    for node in model_document.nodes:
        if node.ref_kind is None or node.ref_name is None:
            continue
        keywords = ref_declaration_keywords(node.ref_kind)
        matching = sorted(
            document_id
            for document_id, document in documents_by_id.items()
            if document_id not in placed
            and _document_declares(document, keywords=keywords, name_key=node.ref_name.key)
        )
        for document_id in matching:
            ordered.append(documents_by_id[document_id])
            placed.add(document_id)
    return ordered


def _document_declares(
    document: TmdlDocument,
    *,
    keywords: frozenset[str],
    name_key: str,
) -> bool:
    return any(
        node.kind is NodeKind.DECLARATION
        and (node.keyword or "").casefold() in keywords
        and node.name is not None
        and node.name.key == name_key
        for node in document.nodes
    )
