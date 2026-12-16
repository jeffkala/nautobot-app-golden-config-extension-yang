# External Interactions

This document describes external dependencies and prerequisites for this App to operate, including system requirements, API endpoints, interconnection or integrations to other applications or services, and similar topics.

## External System Integrations

### From the App to Other Systems

- **Network devices over gNMI and NETCONF**: the app reads YANG module inventories and configuration from devices in Golden Config scope, using the credentials from each device's Secrets Group (through nautobot-plugin-nornir). Reads only; configuration push is a later, approval-gated feature.
- **Public YANG catalogs**: when a device cannot serve module source (gNMI), sources are fetched from the [OpenConfig public models](https://github.com/openconfig/public) and [YangModels/yang](https://github.com/YangModels/yang) repositories.

### From Other Systems to the App

None.

## Nautobot REST API endpoints

The app does not add REST API endpoints in version `0.1.0a0`.
