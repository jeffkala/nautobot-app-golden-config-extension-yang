# App Overview

This document provides an overview of the App including critical information and important considerations when applying it to your Nautobot environment.

!!! note
    Throughout this documentation, the terms "app" and "plugin" will be used interchangeably.

## Description

Golden Config – YANG Extension lets [Golden Config](https://docs.nautobot.com/projects/golden-config/en/latest/) check and fix device configuration through YANG models instead of CLI text:

- **Discovery**: one job records the YANG modules, features and deviations each software version advertises over gNMI, NETCONF or RESTCONF, and compiles the ones its rules need into a YANG schema.
- **Golden Config's own jobs**: for a YANG platform, the app's dispatcher backs up rule paths, stores intended data and deploys config plans; its compliance and remediation functions compare and fix JSON rules.
- **Normalization**: backup and intended data are parsed with libyang and normalized to RFC 7951 JSON (defaults stripped, lists sorted by key, secrets masked) before Golden Config compares them.
- **A control pack**: Golden Config properties and Jinja snippets for a security baseline, ready to sync from Git.
- **Upgrade impact and pre-flight**: compares the schemas of two software versions and validates intended data against the target.

## Audience (User Personas) - Who should use this App?

- Network engineers who already use Golden Config for CLI compliance and want structured, model-driven compliance without learning YANG tooling.
- Automation teams standardizing on gNMI or NETCONF who need compliance and upgrade checks inside their source of truth.

## Authors and Maintainers

- Jeff Kala (@jeffkala)

## Nautobot Features Used

The app depends on Golden Config and nautobot-plugin-nornir and reuses their models, jobs and views: compliance features, rules and results, config plans, settings and device scope, Nornir inventory and Secrets Group credentials. Software versions (`dcim.SoftwareVersion`) anchor discovered schemas.

### Extras

- **Job**: Discover YANG Schemas.
- **Custom validator**: checks the paths of compliance rules on YANG platforms.
- **Software Version tab**: YANG.
