# YANG Schema

The YANG modules one software version supports, as discovery found them on a representative device, compiled into one schema. Discovery creates and updates these records; you don't edit them.

Golden Config's jobs use the schema of the device's software version to read rule paths, validate intended data and build remediation. A software version has one schema, plus one per device type when discovery runs with **Per device type**; a device uses its device type's schema when there is one.

- `software_version` (Software Version): The version the schema describes.
- `device_type` (Device Type): The device type the schema is for; empty for the version's schema.
- `protocol` (choice): The protocol devices on this version are read and changed over: `gnmi`, `netconf` or `restconf`. A device's config context can override it.
- `protocols` (list): The protocols that answered during discovery.
- `modules` (list): Every module the device advertised, with its revision, features and deviations, and the submodules and other sources the schema needed. Entries with a `sha256` have their source stored as a [YANG Module](yangmodule.md) and compiled.
- `fingerprint` (string): SHA-256 of the inventory and the module sources; it changes whenever the compiled schema would.
- `compile_status` (choice): `pending`, `ok`, `missing_imports` or `error`.
- `compile_log` (text): What discovery logged while fetching and compiling.
- `missing_imports` (list): Modules the schema imports but no source was found for.
- `path_status` (dictionary): For each rule and catalog path, what discovery read: `verified`, `empty`, `error` or `not_in_schema`, with the node kind, leaf type and detail.
- `discovered_at` (date and time): When discovery last updated the schema.
- `discovered_from` (Device): The device discovery read.
