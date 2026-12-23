"""Local TMDL ModelStore adapter: deterministic document loading and merging."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pbikit.adapters.tmdl.atomic import commit_plan_files
from pbikit.adapters.tmdl.parser import parse_tmdl, read_tmdl
from pbikit.adapters.tmdl.snapshot_builder import build_snapshot
from pbikit.adapters.tmdl.syntax import ref_declaration_keywords
from pbikit.domain.diagnostics import Diagnostic, order_diagnostics
from pbikit.domain.document import NodeKind
from pbikit.domain.documents import ROOT_FILE_ORDER
from pbikit.domain.values import DocumentId, Severity
from pbikit.errors import PbikitError
from pbikit.ports.model_store import LoadedModel, ModelLocation

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pbikit.domain.change_plan import ChangePlan, CommitResult, FileChange
    from pbikit.domain.document import TmdlDocument

__all__ = ["LocalModelStore", "rebuild_loaded_model"]


class LocalModelStore:
    """Load and atomically commit a local TMDL model."""

    def __init__(
        self,
        *,
        replace: Callable[[Path, Path], None] | None = None,
        rename: Callable[[Path, Path], None] | None = None,
    ) -> None:
        self._replace = replace if replace is not None else rename

    def commit(self, plan: ChangePlan) -> CommitResult:
        """Commit all file changes in ``plan`` atomically or fail closed."""
        return commit_plan_files(plan, replace=self._replace)

    def load(self, location: ModelLocation) -> LoadedModel:
        """Read every definition document except TMDLScripts and build a snapshot."""
        if not location.model_file.is_file():
            raise PbikitError(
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
                raise PbikitError(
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
            raise PbikitError(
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
    for root_name in ROOT_FILE_ORDER:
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


def rebuild_loaded_model(
    loaded: LoadedModel,
    changes: tuple[FileChange, ...],
) -> LoadedModel:
    """Apply in-memory file text changes, rebuild the snapshot, and keep diagnostics ordered."""
    changes_by_id = {change.document_id: change for change in changes}
    parsed_documents: dict[str, TmdlDocument] = {}
    parser_diagnostics: list[Diagnostic] = []
    for document in loaded.documents:
        change = changes_by_id.get(document.document_id)
        if change is None:
            parsed_documents[document.document_id.value] = document
            continue
        if change.is_deletion:
            continue
        parsed = parse_tmdl(
            document.document_id,
            change.new_text,
            has_bom=change.has_bom,
        )
        parsed_documents[document.document_id.value] = parsed.document
        parser_diagnostics.extend(parsed.diagnostics)
    for change in changes:
        if change.document_id.value in parsed_documents or change.is_deletion:
            continue
        parsed = parse_tmdl(change.document_id, change.new_text, has_bom=change.has_bom)
        parsed_documents[change.document_id.value] = parsed.document
        parser_diagnostics.extend(parsed.diagnostics)
    model_document = parsed_documents.get("model.tmdl")
    if model_document is None:
        raise PbikitError(
            code="model.missing-definition",
            message="The model definition is missing model.tmdl.",
            hint="Pass --model PATH with a model that contains model.tmdl.",
        )
    ordered_documents = _order_documents(parsed_documents, model_document)
    snapshot = build_snapshot(ordered_documents)
    document_ids = tuple(document.document_id for document in ordered_documents)
    retained_diagnostics = [
        diagnostic
        for diagnostic in loaded.diagnostics
        if diagnostic.source is None or diagnostic.source.document not in changes_by_id
    ]
    diagnostics = order_diagnostics(
        (*retained_diagnostics, *parser_diagnostics),
        document_ids,
    )
    return LoadedModel(
        location=loaded.location,
        documents=ordered_documents,
        snapshot=snapshot,
        diagnostics=diagnostics,
    )
