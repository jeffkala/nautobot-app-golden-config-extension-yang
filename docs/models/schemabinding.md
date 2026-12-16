# Schema Binding

Which [Schema Set](schemaset.md) a Software Version runs over a protocol. Discovery creates and updates bindings. You can also edit them, for example to point a version at a set discovered from a different device.

A binding normally applies to every device type running the version. Set `device_type` only when a hardware model needs its own deviations; that binding then wins for devices of that type.

- `software_version` (Software Version): The version.
- `protocol` (choice): `gnmi`, `netconf` or `restconf`.
- `device_type` (Device Type, optional): Limit the binding to one device type.
- `schema_set` (Schema Set): The set the version runs.

A version can have only one binding per protocol without a device type.
