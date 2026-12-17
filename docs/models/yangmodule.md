# YANG Module

One revision of a YANG module, with its source. Discovery creates these records; you don't edit them.

A module is identified by its name, revision and the SHA-256 of its source. Two records can share a name and revision when a vendor ships different source under the same revision date. The detail page lists such conflicts, and the upgrade impact report flags them.

Discovery stores only the modules a YANG schema needs: the modules of the rule and catalog paths, with their imports, includes and deviations. The rest of a device's inventory is kept in the schema's module list, without source.

- `name` (string): Module name.
- `revision` (string): Revision date, `YYYY-MM-DD`. Empty when the module has none.
- `sha256` (string): SHA-256 of the source.
- `source` (text): The YANG source.
