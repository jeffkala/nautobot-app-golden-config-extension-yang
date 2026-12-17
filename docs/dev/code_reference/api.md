# Golden Config – YANG Extension API Package

The app's REST API lives under `/api/plugins/golden-config-extension-yang/`. Endpoints support filtering with the same filters as the UI, and Nautobot's object permissions. The interactive schema is at `/api/docs/`.

| Endpoint | Model |
|---|---|
| `yang-modules/` | [YANG Module](../../models/yangmodule.md) |
| `schema-sets/` | [Schema Set](../../models/schemaset.md) |
| `schema-members/` | [Schema Member](../../models/schemamember.md) |
| `schema-bindings/` | [Schema Binding](../../models/schemabinding.md) |
| `module-adoptions/` | [Module Adoption](../../models/moduleadoption.md) |
| `tracked-paths/` | [Tracked Path](../../models/trackedpath.md) |
| `yang-rule-extensions/` | [YANG Rule Extension](../../models/yangruleextension.md) |
| `yang-platform-settings/` | [YANG Platform Setting](../../models/yangplatformsetting.md) |
| `drift-acceptances/` | [Drift Acceptance](../../models/driftacceptance.md) |

Discovery creates and updates YANG modules, schema sets, schema members and tracked paths, so the API only reads and deletes them; the other endpoints support the full set of operations. A drift acceptance's `accepted_by` is set to the requesting user.

::: nautobot_golden_config_extension_yang.api
    options:
        show_submodules: true
