# YANG Path

One config node of a [YANG Schema](yangschema.md): a container, list, leaf or leaf-list that a device can be configured with. Discovery stores every config path of the release when it compiles the schema, and replaces them when the schema changes, so you don't edit these records and nothing links to them. State data, RPCs, actions and notifications are not stored.

The paths power the CLI-to-Path Finder, the check on compliance rule paths, the **Config Paths** of a software version's **YANG** tab and the upgrade impact report. Find them under **Golden Config > YANG > YANG Paths**, filtered by platform, software version, schema, module or kind, or searched by path and description.

- `yang_schema` (YANG Schema): The schema the path belongs to. Deleting the schema deletes its paths.
- `path` (string): The canonical path without list keys, such as `srl_nokia-system:system/srl_nokia-ssh:ssh-server/timeout`. Rules add the keys of each list they select.
- `kind` (string): `container`, `list`, `leaf` or `leaf-list`.
- `type` (string): The leaf type, such as `uint16`, or a typedef with its base type, such as `name (string)`; empty for containers and lists.
- `module` (string): The module that defines the node; for an augment, the augmenting module.
- `description` (text): The node's YANG description, on one line.
