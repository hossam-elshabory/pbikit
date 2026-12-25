"""Application use-case behavior for ``measure list``."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from pbikit.adapters.tmdl.store import LocalModelStore
from pbikit.application.measures import list_measures
from pbikit.errors import PbikitError
from pbikit.ports.model_store import LoadedModel, ModelLocation

if TYPE_CHECKING:
    from pathlib import Path


def _load_model(tmp_path: Path, table_text: str) -> LoadedModel:
    definition = tmp_path / "M.SemanticModel" / "definition"
    tables = definition / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    (definition / "model.tmdl").write_text(
        "model M\n\nref table T\n", encoding="utf-8", newline="\n"
    )
    (tables / "T.tmdl").write_text(table_text, encoding="utf-8", newline="\n")
    return LocalModelStore().load(
        ModelLocation(model_file=definition / "model.tmdl", definition_dir=definition)
    )


def test_list_measures_returns_canonical_table_name_when_filtered_table_has_no_measures(
    tmp_path: Path,
) -> None:
    loaded = _load_model(
        tmp_path,
        "table 'Ventes Éclair'\n\tcolumn A\n\t\tdataType: int64\n",
    )

    result = list_measures(loaded, table_name="ventes éclair")

    assert result.table == "Ventes Éclair"
    assert result.measures == ()


def test_list_measures_rejects_missing_table_filter(tmp_path: Path) -> None:
    loaded = _load_model(
        tmp_path,
        "table T\n\tcolumn A\n\t\tdataType: int64\n",
    )

    with pytest.raises(PbikitError) as exc_info:
        list_measures(loaded, table_name="Missing")

    assert exc_info.value.code == "table.not-found"
