# YANG Module

One revision of a YANG module that a device advertised. Discovery creates these records; you don't edit them.

A module is identified by its name, revision and the SHA-256 of its source. Two records can share a name and revision when a vendor ships different source under the same revision date. The detail page lists such conflicts, and the upgrade impact report flags them.

Discovery stores the source only for modules the control catalog needs (the module of each catalog path and its imports, includes and deviations). Every other advertised module is kept as an inventory row without source.

- `name` (string): Module name.
- `revision` (string): Latest revision date, `YYYY-MM-DD`. Empty when the device reports none.
- `namespace` (string): XML namespace.
- `organization` (string): The module's `organization` statement.
- `sha256` (string): SHA-256 of the source. Empty without source.
- `source` (text): The YANG source.
- `origin` (choice): Where the source came from: `device`, `public_catalog` or `uploaded`.
