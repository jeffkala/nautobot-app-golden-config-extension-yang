# Module Adoption

Whether a module of a [Schema Set](schemaset.md) is used for rules. Discovery creates one record per in-scope module with status `discovered`.

- `discovered`: Newly found; not yet reviewed.
- `adopted`: Approved for compliance rules.
- `ignored`: Not used.
- `needs_review`: The module was reviewed (adopted or ignored) on the previous Schema Set for this platform and protocol, and its revision or source changed in this one. `review_detail` lists the catalog paths added, removed or changed.

When discovery creates a Schema Set for a platform and protocol that already had one, it carries each reviewed module forward: the same revision and source keeps its status, and a changed revision or source becomes `needs_review`. Modules that were never reviewed start as `discovered`.

- `schema_set` (Schema Set): The set.
- `module` ([YANG Module](yangmodule.md)): The module.
- `status` (choice): See above.
- `adopted_by` (User): The user who last set the status. Set automatically.
- `adopted_at` (datetime): When the module was adopted. Set automatically, and cleared when the status moves away from adopted.
- `note` (string): Free text.
- `review_detail` (JSON): Path changes since the previous revision.

The module must be a member of the Schema Set. Bulk edit changes only the note; change the status with **Adopt Selected** or **Ignore Selected** on the YANG tab, or by editing one adoption, so the app records who changed it.
