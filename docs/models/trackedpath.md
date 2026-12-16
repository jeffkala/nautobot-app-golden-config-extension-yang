# Tracked Path

A control catalog path in a [Schema Set](schemaset.md), with the result of the verification probe. Discovery creates these records for every catalog path the compiled schema supports.

- `advertised`: The compiled schema has the path; it has not been probed yet.
- `verified`: The probe read data at the path.
- `empty`: The probe succeeded but the device returned no data. The path is supported but not configured.
- `error`: The probe failed. `detail` holds the error.

Fields:

- `schema_set` (Schema Set): The set.
- `canonical_path` (string): The path, in `module:node/child[key=value]` form.
- `node_kind` (choice): `container`, `list`, `leaf` or `leaf-list`.
- `config` (boolean): The node is configuration (`config true`).
- `leaf_type` (string): Type of a leaf or leaf-list.
- `status` (choice): See above.
- `last_checked` (datetime): When the probe last ran.
- `detail` (text): Probe error or notes.
