# Schema Set

The set of modules one device advertises over one protocol, with the features and deviations it applies. Discovery creates these records.

A Schema Set is identified by a fingerprint: a SHA-256 over the protocol and each module's name, revision, features, deviations and import-only flag. Devices that advertise the same modules share one Schema Set, so discovering a second device on the same software version reuses the first device's record.

- `fingerprint` (string): Unique SHA-256 fingerprint.
- `protocol` (choice): `gnmi`, `netconf` or `restconf`.
- `discovered_at` (datetime): When discovery first recorded the set.
- `discovered_from` (Device): The device discovery read it from. Cleared if that device is deleted.
- `compile_status` (choice): Result of compiling the catalog-scope modules with libyang: `pending`, `ok`, `missing_imports` or `error`.
- `compile_log` (text): libyang errors and warnings from the compile.
- `missing_imports` (list): Modules the compile needed but the device did not provide.
