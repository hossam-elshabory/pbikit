# Lossless TMDL document tree with surgical span edits, validated before atomic commit

pbikit edits users' semantic-model files on disk, where the cost of corrupting formatting, comments, expressions, or unknown constructs is high and often invisible. We keep every TMDL file as original text plus a span-and-trivia tree: untouched regions are emitted by slicing original bytes, edits replace only their spans, the resulting model is validated before any write, and a change plan commits all affected files atomically with rollback on partial failure — failing closed when syntax is ambiguous. We rejected the simpler parse-into-objects-then-re-render approach because it normalises line endings, drops unknown properties, and cannot guarantee byte-identical no-op round-trips.

**Considered Options**: parse into typed objects and re-render from templates (as the earlier local writer did); generic parser-generator grammar; lossless refactoring-style span edits.
