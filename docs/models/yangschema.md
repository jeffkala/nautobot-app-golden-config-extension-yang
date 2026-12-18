# YANG Schema

The YANG modules one software version supports, as discovery found them on a representative device, compiled into one schema. Discovery creates and updates these records; you don't edit them.

Golden Config's jobs use the schema of the device's software version to read rule paths, validate intended data and build remediation. A software version has one schema, plus one per device type when discovery runs with **Per device type**; a device uses its device type's schema when there is one.

- `software_version` (Software Version): The version the schema describes.
- `device_type` (Device Type): The device type the schema is for; empty for the version's schema.
- `protocol` (choice, shown as **Preferred protocol**): The protocol devices on this version are read and changed over: `gnmi`, `netconf` or `restconf`. A device's config context can override it.
- `protocols` (list, shown as **Protocols that answered**): Every protocol the device answered on during discovery. Discovery picks the preferred protocol from these, gNMI first; the list is there so you can see what else the release supports.
- `modules` (list): Every module the device advertised, with its revision, features and deviations, and the submodules and other sources the schema needed. Entries with a `sha256` have their source stored as a [YANG Module](yangmodule.md) and compiled.
- `fingerprint` (string): SHA-256 of the inventory and the module sources; it changes whenever the compiled schema would.
- `compile_status` (choice): `pending`; `ok`; `missing_imports` when modules import modules the device did not serve; `partial` when the schema compiled but libyang rejected some vendor modules, which are left out and named in the compile log; or `error` when nothing compiled. Repairs of known vendor defects are listed in the compile log as warnings and do not change the status.
- `compile_log` (text): What discovery logged while fetching and compiling.
- `missing_imports` (list): Modules the schema imports but no source was found for.
- `path_status` (dictionary): For each rule and catalog path, what discovery read: `verified`, `empty`, `error` or `not_in_schema`, with the node kind, leaf type and detail.
- `discovered_at` (date and time): When discovery last updated the schema.
- `discovered_from` (Device): The device discovery read the modules from. Every device on the version is assumed to serve the same modules, so this tells you which one to look at when the schema looks wrong.

Discovery writes every field. Select schemas in the list and use **Edit Selected** to add or remove tags, set custom fields or add a note. The detail page shows these fields at full width. After Nautobot's own tabs come **Rule Paths**, **Upgrade Impact**, **Modules** and **Compile Log**; **Rule Paths** and **Modules** show their counts. The **Rule Paths** tab is a paginated table with each status as a badge. The **Modules** tab is paginated, its gear picks the columns, and its search box matches module names, revisions and deviations. A module's name links to its stored source. **Source** reads **Stored** when the device served the module, and **Not served** when the device advertised it but would not send it (SR Linux does this for its `srl_nokia-tools-*` modules). A module that isn't served is left out of the compiled schema. That only matters when another module imports it, and those modules appear under `missing_imports`.

## Rule Path Status

Discovery reads only the paths of the platform's compliance rules from the device. Every other path shows whether the release has it.

| Badge | `path_status` | Meaning |
|---|---|---|
| **Configured** | `verified` | The device returned configuration at this path. |
| **Not configured** | `empty` | The release has the path, but nothing is configured there on the device discovery read. Compliance of that rule compares against an empty value. |
| **Read failed** | `error` | The device rejected the read; the detail column gives its reason. |
| **Not in release** | `not_in_schema` | The schema has no such config path. A rule using it can't work on this software version. |
| **In release** | (none) | The schema has the path, but discovery has not read it, because no rule used it at discovery time. |
