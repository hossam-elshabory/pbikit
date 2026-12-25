# Scripted agent evaluation

Run once before the 1.0.0 release gate as the documented evaluation for the four
bundled Agent Skills. The scenarios exercise the real CLI against temporary copies
of the realistic fixture `tests/fixtures/models/sales/Sales.SemanticModel`; no
files under `tests/fixtures/` are modified.

- **Date:** 2026-12-23 (UTC)
- **Package:** `pbikit 1.0.0` from the repository source tree (`uv run pbikit`)
- **Platform:** Linux, Python 3.14 (supported range: Python 3.12 or newer; CI tests
  Python 3.12, 3.13, and 3.14), offline temporary copies of the Sales fixture

All scenarios follow the skill workflow: locate → inspect where needed → plan with
`--dry-run` → apply → validate with `--json`, then confirm the observed result.
The fixture intentionally contains `futureCompatibilityFlag`, so the advisory
`tmdl.unknown-property` warning is reported throughout and remains advisory.

## Scenario 1 — add measure

**Task:** Add a validated DAX measure with metadata to the `Sales` table.

**Commands executed:**

```bash
pbikit measure add --model <tmp>/Sales.SemanticModel --table Sales \
  --name "Average Sales Amount" \
  --expression "DIVIDE([Total Sales], COUNTROWS(Sales))" \
  --format-string "0.00" --display-folder "Revenue" \
  --description "Average sales amount per row." --dry-run --json
pbikit measure add --model <tmp>/Sales.SemanticModel --table Sales \
  --name "Average Sales Amount" \
  --expression "DIVIDE([Total Sales], COUNTROWS(Sales))" \
  --format-string "0.00" --display-folder "Revenue" \
  --description "Average sales amount per row." --json
pbikit model validate --model <tmp>/Sales.SemanticModel --json
pbikit measure list --model <tmp>/Sales.SemanticModel --table Sales --json
```

**Observed results:**

- Dry-run exited `0` with `ok: true`, `data.applied: false`, `data.changed_files: []`,
  and a plan inserting `Average Sales Amount` into `tables/Sales.tmdl`.
- Apply exited `0` with `ok: true`, `data.applied: true`, and
  `data.changed_files: ["tables/Sales.tmdl"]`.
- Validation exited `0` with `data.valid: true`, `error_count: 0`, and
  `warning_count: 1` (the pre-existing `tmdl.unknown-property` advisory).
- `measure list --table Sales --json` returned the new measure with the full
  expression `DIVIDE([Total Sales], COUNTROWS(Sales))`; the file contains the
  `///` description, canonical property order, and untouched surrounding content.
- **Result: PASS.**

## Scenario 2 — fix broken reference

**Task:** Validate a model containing a measure with an unknown table reference,
remediate it with `measure update`, and confirm a clean validation.

**Setup:** On a temporary copy, an existing measure
`measure 'Broken Total' = SUM(Missing[Amount])` was inserted into
`tables/Sales.tmdl` to represent a model with a broken DAX reference.

**Commands executed:**

```bash
pbikit model validate --model <tmp>/Sales.SemanticModel --json    # exits 1
pbikit measure update --model <tmp>/Sales.SemanticModel --table Sales \
  --name "Broken Total" --expression "SUM(Sales[Quantity] * Sales[NetPrice])" --json
pbikit model validate --model <tmp>/Sales.SemanticModel --json
```

**Observed results:**

- Broken model validation exited `1` with `ok: false`,
  `error.code: "validation.failed"`, and one hard diagnostic:
  `dax.reference.unknown-table` at `tables/Sales.tmdl` line 49 column 31 with the
  hint to use or declare an existing table. The pre-existing unknown property was
  reported as an advisory warning.
- `measure update` exited `0` with `ok: true`, `data.applied: true`, and
  `data.changed_files: ["tables/Sales.tmdl"]`, rewriting only the measure
  expression.
- Re-running validation exited `0` with `data.valid: true`, `error_count: 0`, and
  `warning_count: 1` (the pre-existing advisory only).
- **Result: PASS.**

## Scenario 3 — add relationship

**Task:** Add a relationship with non-default options between two existing
endpoints and verify it in the model.

**Commands executed:**

```bash
pbikit relationship add --model <tmp>/Sales.SemanticModel \
  --from-table Sales --from-column SalesKey \
  --to-table Product --to-column ProductKey \
  --cross-filtering-behavior bothDirections --no-is-active --dry-run --json
pbikit relationship add --model <tmp>/Sales.SemanticModel \
  --from-table Sales --from-column SalesKey \
  --to-table Product --to-column ProductKey \
  --cross-filtering-behavior bothDirections --no-is-active --json
pbikit model validate --model <tmp>/Sales.SemanticModel --json
pbikit model inspect --model <tmp>/Sales.SemanticModel --details --json
```

**Observed results:**

- Dry-run exited `0` with `ok: true`, `data.applied: false`, `data.changed_files: []`,
  and a plan inserting one relationship into `relationships.tmdl`.
- Apply exited `0` with `ok: true`, `data.applied: true`, a generated UUID v4
  identifier, and `data.changed_files: ["relationships.tmdl"]`.
- The inserted TMDL block contained `fromColumn: Sales.SalesKey`,
  `toColumn: Product.ProductKey`, `isActive: false`, and
  `crossFilteringBehavior: bothDirections` in canonical order, with existing
  relationships and the `///` description untouched.
- Validation exited `0` with `data.valid: true`, `error_count: 0`, and
  `warning_count: 1` (the pre-existing advisory only).
- `model inspect --details --json` reported `counts.relationships: 3` and the new
  relationship with the expected endpoints, inactive state, and both-directions
  cross-filtering.
- **Result: PASS.**

## Summary

| Scenario | Outcome | Key evidence |
| --- | --- | --- |
| Add measure | PASS | Dry-run zero writes, apply changed `tables/Sales.tmdl`, validate exit 0, `measure list` shows measure |
| Fix broken reference | PASS | Validate exit 1 with `dax.reference.unknown-table`, `measure update` changed `tables/Sales.tmdl`, revalidate exit 0 |
| Add relationship | PASS | Dry-run zero writes, apply changed `relationships.tmdl` with UUID v4, validate exit 0, inspect shows 3 relationships |
