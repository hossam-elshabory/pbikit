"""Generic byte-identical round-trip and byte-preservation tests."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from pdikit.adapters.tmdl.discovery import discover_model
from pdikit.adapters.tmdl.store import LocalModelStore
from pdikit.cli import cli
from pdikit.domain.values import Severity

if TYPE_CHECKING:
    from collections.abc import Callable

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
MODELS_DIR = FIXTURES / "models"
SNIPPETS_DIR = FIXTURES / "snippets" / "tmdl"


def _model_definitions() -> list[Path]:
    definitions = sorted(MODELS_DIR.glob("**/definition"))
    assert definitions
    return definitions


def _valid_snippets() -> list[Path]:
    snippets = sorted(
        path for path in SNIPPETS_DIR.glob("*.tmdl") if not path.name.startswith("malformed_")
    )
    assert snippets
    return snippets


def _snapshot_files(root: Path) -> dict[str, tuple[bytes, int]]:
    return {
        path.relative_to(root).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.mark.parametrize("definition_dir", _model_definitions(), ids=lambda path: path.as_posix())
def test_every_valid_model_loads_byte_identically_without_writing(
    definition_dir: Path,
    tmp_path: Path,
) -> None:
    source_model = definition_dir.parent
    root = tmp_path / source_model.name
    shutil.copytree(source_model, root)
    copied_definition = root / "definition"
    before = _snapshot_files(root)
    location = discover_model(copied_definition / "model.tmdl")
    loaded = LocalModelStore().load(location)
    after = _snapshot_files(root)
    assert after == before
    for document in loaded.documents:
        on_disk = (copied_definition / document.document_id.value).read_bytes()
        assert document.to_bytes() == on_disk
        assert document.render_text() == on_disk.decode("utf-8")
    assert all(diagnostic.severity is not Severity.ERROR for diagnostic in loaded.diagnostics)
    assert loaded.snapshot.tables


@pytest.mark.parametrize("snippet_path", _valid_snippets(), ids=lambda path: path.name)
def test_every_valid_snippet_round_trips_byte_identically_through_store(
    snippet_path: Path,
    tmp_path: Path,
) -> None:
    data = snippet_path.read_bytes()
    model_dir = tmp_path / snippet_path.stem / "Snippet.SemanticModel"
    definition = model_dir / "definition"
    (definition / "tables").mkdir(parents=True)
    (definition / "model.tmdl").write_bytes(b"model SnippetModel\n")
    snippet_file = definition / "tables" / "Snippet.tmdl"
    snippet_file.write_bytes(data)
    loaded = LocalModelStore().load(discover_model(model_dir))
    documents = {document.document_id.value: document for document in loaded.documents}
    snippet_document = documents["tables/Snippet.tmdl"]
    assert snippet_document.to_bytes() == data
    assert snippet_file.read_bytes() == data
    assert all(item.severity is not Severity.ERROR for item in loaded.diagnostics)


def _write_variant(root: Path, transform: Callable[[str], bytes]) -> None:
    definition = root / "definition"
    (definition / "tables").mkdir(parents=True)
    model_text = "model M\n\tculture: en-US\n"
    table_text = (
        "table T\n"
        "\tcolumn A\n"
        "\t\tdataType: string\n"
        "\tmeasure M = ```\n"
        "\t\tSUM(T[A])   \n"
        "\t\t \n"
        "\t\t```\n"
    )
    (definition / "model.tmdl").write_bytes(transform(model_text))
    (definition / "tables" / "T.tmdl").write_bytes(transform(table_text))


def _identity(text: str) -> bytes:
    return text.encode("utf-8")


def _crlf(text: str) -> bytes:
    return text.replace("\n", "\r\n").encode("utf-8")


def _lf(text: str) -> bytes:
    return text.replace("\r\n", "\n").encode("utf-8")


def _bom(text: str) -> bytes:
    return b"\xef\xbb\xbf" + text.encode("utf-8")


def _no_final_newline(text: str) -> bytes:
    return text.rstrip("\n").encode("utf-8")


def _spaces(text: str) -> bytes:
    lines = []
    for line in text.split("\n"):
        index = 0
        while index < len(line) and line[index] == "\t":
            index += 1
        lines.append("  " * index + line[index:])
    return "\n".join(lines).encode("utf-8")


def _tabs(text: str) -> bytes:
    return text.encode("utf-8")


@pytest.mark.parametrize(
    "transform",
    [_identity, _crlf, _lf, _bom, _no_final_newline, _spaces, _tabs],
    ids=["base", "crlf", "lf", "bom", "no-final-newline", "spaces", "tabs"],
)
def test_byte_preservation_variants_load_and_inspect_unchanged(
    tmp_path: Path,
    transform: Callable[[str], bytes],
) -> None:
    model_dir = tmp_path / "M.SemanticModel"
    _write_variant(model_dir, transform)
    definition = model_dir / "definition"
    before = {
        path.relative_to(definition).as_posix(): path.read_bytes()
        for path in sorted(definition.rglob("*.tmdl"))
    }
    loaded = LocalModelStore().load(discover_model(model_dir))
    for document in loaded.documents:
        assert document.to_bytes() == before[document.document_id.value]
    assert not [d for d in loaded.diagnostics if d.severity is Severity.ERROR]

    result = CliRunner().invoke(cli, ("model", "inspect", "--model", str(model_dir), "--json"))
    assert result.exit_code == 0, result.output
    after = {
        path.relative_to(definition).as_posix(): path.read_bytes()
        for path in sorted(definition.rglob("*.tmdl"))
    }
    assert after == before


def test_oddities_such_as_trailing_whitespace_and_unicode_round_trip(tmp_path: Path) -> None:
    model_dir = tmp_path / "Odd.SemanticModel"
    _write_variant(model_dir, _identity)
    table = model_dir / "definition" / "tables" / "T.tmdl"
    original = table.read_bytes()
    assert b"SUM(T[A])   \n" in original
    assert b"\t\t \n" in original
    before = table.stat().st_mtime_ns
    result = CliRunner().invoke(cli, ("model", "inspect", "--model", str(model_dir), "--json"))
    assert result.exit_code == 0
    assert table.read_bytes() == original
    assert table.stat().st_mtime_ns == before


def test_tmdl_scripts_folder_is_excluded_from_loading(tmp_path: Path) -> None:
    model_dir = tmp_path / "Scripts.SemanticModel"
    _write_variant(model_dir, _identity)
    scripts = model_dir / "definition" / "TMDLScripts"
    scripts.mkdir()
    (scripts / "createOrReplace.tmdl").write_bytes(b"\xff\xfe bad encoding")
    loaded = LocalModelStore().load(discover_model(model_dir))
    assert [document.document_id.value for document in loaded.documents] == [
        "model.tmdl",
        "tables/T.tmdl",
    ]
    assert not [d for d in loaded.diagnostics if d.severity is Severity.ERROR]


def test_remaining_unreferenced_documents_are_ordered_after_referenced_ones(tmp_path: Path) -> None:
    model_dir = tmp_path / "Order.SemanticModel"
    _write_variant(model_dir, _identity)
    definition = model_dir / "definition"
    (definition / "relationships.tmdl").write_bytes(b"")
    (definition / "tables" / "AOrphan.tmdl").write_bytes(b"table AOrphan\n")
    (definition / "tables" / "ZOrphan.tmdl").write_bytes(b"table ZOrphan\n")
    model_text = "model M\n\tculture: en-US\n\nref table T\n"
    (definition / "model.tmdl").write_bytes(model_text.encode())
    loaded = LocalModelStore().load(discover_model(model_dir))
    assert [document.document_id.value for document in loaded.documents] == [
        "model.tmdl",
        "relationships.tmdl",
        "tables/T.tmdl",
        "tables/AOrphan.tmdl",
        "tables/ZOrphan.tmdl",
    ]


def test_copying_fixture_model_does_not_modify_source_fixture(tmp_path: Path) -> None:
    source = _model_definitions()[0].parents[1]
    before = _snapshot_files(source)
    copied = tmp_path / source.name
    shutil.copytree(source, copied)
    CliRunner().invoke(cli, ("model", "inspect", "--model", str(copied), "--json"))
    assert _snapshot_files(source) == before
