# YANG Path

One config node of a [YANG Schema](yangschema.md): a container, list, leaf or leaf-list that a device can be configured with. Discovery stores every config path of the release when it compiles the schema, and replaces them when the schema changes, so you don't edit these records and nothing links to them. State data, RPCs, actions and notifications are not stored.

The paths power the CLI-to-Path Finder, the check on compliance rule paths, the **Config Paths** of a software version's **YANG** tab and the upgrade impact report. Find them under **Golden Config > YANG > YANG Paths**. The list is a tree: it opens at the top-level nodes, and the caret beside a node expands the nodes under it. The filter icon beside a node lists that node and everything below it (the `subtree` filter); the filter panel offers the same filter, and **Maximum depth**, which the menu link sets to 1. Filtering by platform, software version or schema keeps the tree. Any other filter, such as module, kind or a search of paths and descriptions, or a sort, lists full paths instead.

- `yang_schema` (YANG Schema): The schema the path belongs to. Deleting the schema deletes its paths.
- `parent` (YANG Path): The node one path segment up in the same schema; empty for top-level nodes.
- `path` (string): The canonical path without list keys, such as `srl_nokia-system:system/srl_nokia-ssh:ssh-server/timeout`. Rules add the keys of each list they select.
- `kind` (string): `container`, `list`, `leaf` or `leaf-list`.
- `type` (string): The leaf type, such as `uint16`, or a typedef with its base type, such as `name (string)`; empty for containers and lists.
- `module` (string): The module that defines the node; for an augment, the augmenting module. In the list and on the path's page it links to that module's source, the revision the path's schema compiled.
- `description` (text): The node's YANG description, on one line.
