# Golden Config – YANG Extension API Package

The app's REST API lives under `/api/plugins/golden-config-extension-yang/`. Endpoints support filtering with the same filters as the UI, and Nautobot's object permissions. The interactive schema is at `/api/docs/`.

| Endpoint | Model |
|---|---|
| `yang-modules/` | [YANG Module](../../models/yangmodule.md) |
| `yang-schemas/` | [YANG Schema](../../models/yangschema.md) |

Discovery creates and updates both, so the API only reads and deletes them.

::: nautobot_golden_config_extension_yang.api
    options:
        show_submodules: true
