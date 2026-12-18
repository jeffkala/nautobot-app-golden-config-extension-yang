# External Interactions

This document describes external dependencies and prerequisites for this App to operate, including system requirements, API endpoints, interconnection or integrations to other applications or services, and similar topics.

## External System Integrations

### From the App to Other Systems

- **Network devices over gNMI, NETCONF and RESTCONF**: the app reads YANG module inventories and configuration from devices, and deploys approved config plans to them, using the credentials from each device's Secrets Group (through nautobot-plugin-nornir).

### From Other Systems to the App

None.

## Nautobot REST API endpoints

The app adds endpoints for the records discovery writes:

- `/api/plugins/golden-config-extension-yang/yang-modules/` and `/api/plugins/golden-config-extension-yang/yang-schemas/`: read, delete, notes, and updates of `tags` and `custom_fields`. Discovery writes every other field, so an update leaves those unchanged, and creating a record returns `405 Method Not Allowed`.
- `/api/plugins/golden-config-extension-yang/yang-paths/`: read only, because discovery replaces the rows. Each path includes its `tree_depth`.
