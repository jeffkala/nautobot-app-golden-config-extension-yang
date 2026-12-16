# App Overview

This document provides an overview of the App including critical information and important considerations when applying it to your Nautobot environment.

!!! note
    Throughout this documentation, the terms "app" and "plugin" will be used interchangeably.

## Description

Golden Config – YANG Extension extends [Golden Config](https://docs.nautobot.com/projects/golden-config/en/latest/) with model-driven (YANG) compliance:

- **Discovery**: records the YANG modules, revisions, features and deviations each software version advertises over gNMI and NETCONF, deduplicated into schema sets.
- **Adoption**: you choose which modules matter; only adopted modules' paths can be used in rules.
- **YANG compliance rules**: a Golden Config compliance rule can target a YANG path (native or OpenConfig) instead of a CLI section. CLI and YANG rules coexist on one device.
- **Normalization**: backup and intended data are parsed with libyang and normalized to RFC 7951 JSON (defaults stripped, lists sorted by key, state removed) before Golden Config compares them.
- **Upgrade impact**: compares the schemas of two software versions and flags rules and intended data that would break.

!!! note
    Version `0.1.0a0` contains the project scaffolding, the `yang-adapters` library skeleton and the SR Linux development lab. The features above are delivered in later phases.

## Audience (User Personas) - Who should use this App?

- Network engineers who already use Golden Config for CLI compliance and want structured, model-driven compliance without learning YANG tooling.
- Automation teams standardizing on gNMI or NETCONF who need compliance and upgrade checks inside their source of truth.

## Authors and Maintainers

- Jeff Kala (@jeffkala)

## Nautobot Features Used

The app depends on Golden Config and nautobot-plugin-nornir and reuses their models, jobs and views wherever possible: compliance features, compliance rules, compliance results, settings and device scope, Nornir inventory and Secrets Group credentials. Software versions (`dcim.SoftwareVersion`) anchor discovered schemas.

### Extras

No custom fields, jobs or other extras are installed in version `0.1.0a0`.
