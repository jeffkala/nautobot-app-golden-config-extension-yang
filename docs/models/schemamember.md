# Schema Member

A module in a [Schema Set](schemaset.md). Discovery creates these records.

- `schema_set` (Schema Set): The set.
- `module` ([YANG Module](yangmodule.md)): The module revision.
- `features` (list): Features the device enables for the module.
- `deviations` (list): Names of modules that deviate it.
- `is_import_only` (boolean): The device lists the module for imports only; none of its data nodes are implemented.
- `in_scope` (boolean): A catalog path needs this module, so its source is stored and compiled.
