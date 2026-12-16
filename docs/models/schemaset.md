# Schema Set

The set of modules one device advertises over one protocol, with the features and deviations it applies. Discovery creates these records.

A Schema Set has two fingerprints:

- The inventory fingerprint is a SHA-256 over the protocol and each module's name, revision, features, deviations and import-only flag. When a software version is already bound to a Schema Set with the same inventory fingerprint, rediscovery stops there.
- The fingerprint adds the SHA-256 of each in-scope module's source. Discovery fetches those sources for any version not yet bound, so two versions share a Schema Set only when their modules and sources match. A vendor shipping different source under an unchanged revision gets a new Schema Set, and the compile log flags the module.

- `fingerprint` (string): Unique SHA-256 of the module set and in-scope sources.
- `inventory_fingerprint` (string): SHA-256 of the module set alone.
- `protocol` (choice): `gnmi`, `netconf` or `restconf`.
- `discovered_at` (datetime): When discovery first recorded the set.
- `discovered_from` (Device): The device discovery read it from. Cleared if that device is deleted.
- `compile_status` (choice): Result of compiling the catalog-scope modules with libyang: `pending`, `ok`, `missing_imports` or `error`.
- `compile_log` (text): libyang errors and warnings from the compile.
- `missing_imports` (list): Modules the compile needed but the device did not provide.
