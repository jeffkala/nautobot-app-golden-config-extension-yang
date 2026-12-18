# YANG Module

One revision of a YANG module, with its source. Discovery creates these records; you don't edit them.

A module is identified by its name, revision and the SHA-256 of its source. Two records can share a name and revision when a vendor ships different source under the same revision date. The detail page lists such conflicts, and the upgrade impact report flags them.

Discovery stores the source of every module the device serves, so a schema compiles its whole release. A module the device advertises but does not serve stays in the schema's module list, without source. Discovery writes every field; select modules in the list and use **Edit Selected** to add or remove tags, set custom fields or add a note.

- `name` (string): Module name.
- `revision` (string): Revision date, `YYYY-MM-DD`. Empty when the module has none.
- `sha256` (string): SHA-256 of the source.
- `source` (text): The YANG source.
