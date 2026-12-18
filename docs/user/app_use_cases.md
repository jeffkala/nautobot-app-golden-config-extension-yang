# Using the App

This document describes common use-cases and scenarios for this App.

## General Usage

The app turns a platform into a YANG platform for Golden Config. Once it is, the platform's JSON compliance rules hold YANG paths, and Golden Config's usual jobs back up, render, check and fix them:

| Golden Config job | What the app does for a YANG platform |
| ----------------- | ------------------------------------- |
| Backup Configurations | Reads each rule path over gNMI, NETCONF or RESTCONF, normalizes it with libyang and masks secrets. |
| Generate Intended Configurations | Stores the rendered YAML as JSON, keyed by rule path. |
| Perform Configuration Compliance | Validates the intended data against the device's schema, normalizes it and compares it. |
| Generate Config Plans (remediation) | Lists the changes that make the device match, one JSON change per line. |
| Deploy Config Plans | Applies an approved plan's changes to the device in one transaction. |

The app adds one job of its own, **Discover YANG Schemas**, and the pages under **Golden Config > YANG**.

In v1 a platform is either CLI or YANG: all of its rules are CLI rules, or all are JSON rules holding YANG paths. Golden Config keeps one backup per device, so the two cannot be mixed on one device.

## Discovering YANG Schemas

Run **Discover YANG Schemas** with devices, software versions, or both, or click **Discover YANG Schema** on a software version. For each software version it reads one device; with **Per device type**, one device of each device type, for hardware whose deviations differ. Devices use their device type's schema when there is one, else their software version's:

1. It asks gNMI, NETCONF and RESTCONF for the device's module inventory, and keeps the first that answers in that order. The device's Secrets Group provides the credentials, through nautobot-plugin-nornir.
2. It stores the source of every module the device serves and compiles the whole release. A module with the same name and revision as one already stored is not fetched again, since consecutive releases share most modules. A module the device cannot serve comes from an earlier run, if one stored it. Each config path of the release is stored with its kind, leaf type, defining module and description.
3. It reads every rule path once, with a configuration Get, and records whether the device returned data there.

The job only reads from devices. Running it again for a version whose modules have not changed only reads the rule paths again; select **Force** to fetch every module, flag sources that changed without a new revision, and compile again. Run it again after you add rules, so the new paths are verified.

To use a different protocol for some devices, set it in their config context:

```json
{"nautobot_golden_config_extension_yang": {"protocol": "netconf"}}
```

## Reading the YANG Tab

Each Software Version gets a **YANG** tab:

- **YANG Schemas**: the schemas discovered for the version, with the protocol, the module and config path counts, and the compile status. When the version has several, **Show** picks the schema the rest of the tab describes; **Upgrade Impact** opens that schema's report.
- **Rule Paths**: the status of each rule path, as the [YANG schema page](../models/yangschema.md#rule-path-status) explains.
- **Config Paths**: every config path of the schema, with its kind, leaf type, module and description, paged like any Nautobot list. The search box matches the path or the description; **Open in YANG Paths** opens the same paths in the **YANG Paths** list, which filters them by platform, software version, schema, module or kind.

The **YANG Schemas** list under **Golden Config > YANG** has the same schemas for all platforms, with their rule paths, modules and compile log on separate tabs. Filter it by platform, software version, device type, **Has a device type** (only the per-device-type schemas, or only the general ones), protocol, compile status or the device discovery read.

The tab and the list show only the schemas you have permission to view; without permission to view YANG schemas, the tab says so.

## Upgrade Impact and Pre-flight

Before upgrading devices, open the current version's YANG schema, choose its **Upgrade Impact** tab, and pick the schema to compare with. The report shows:

- **Rule Paths**: for each path of the platform's rules, whether it is unchanged, changed (with the paths added, removed or changed in type below it), added, removed, or supported by neither version.
- **Other Changes in the Rules' Modules**: config paths added, removed or changed in type outside the rule paths, in modules the rule paths use. These are often settings next to what you check today. The list shows the first 200.
- **Same Revision, Different Source**: modules whose revision date is the same in both versions but whose source differs. Revision dates alone would hide these changes.
- **Newly Deviated Modules**: deviations present only in the target.
- **Affected Compliance Rules**: rules whose path is above or below a changed path. A rule whose paths do not parse is left out.
- **Pre-flight**: each device on the source version, with its intended data validated against the target schema. A device that fails lists each error in plain language, so you can fix the intended data before the upgrade. Pre-flight checks at most 50 devices, the first by name; when the version has more, the heading says "the first 50 of N devices".

The report includes only the devices, rules and intended configurations you have permission to view. A target can be another software version's schema, or a device type schema on the same version.

## Adding Compliance Rules

A YANG rule is a standard Golden Config compliance rule on a YANG platform: config type **JSON**, **Custom Compliance** on, and one canonical path per line in **Config to Match**, such as `openconfig-system:system/ntp/servers`. There are two ways to get them, neither of which needs YANG knowledge:

- **The control pack** (see below) creates a feature and a rule for every control the catalog maps.
- **Add YANG Rule from CLI** (on **Golden Config > Compliance Rules**, or **Golden Config > YANG > CLI-to-Path Finder**): choose a platform and a compliance feature, then enter CLI lines, such as `set / system ssh-server mgmt timeout 600`, or keywords, one per line. Each line is matched against reviewed mappings and against the names and descriptions of the platform's config paths, so `idle timeout` finds a `timeout` leaf whose description says so. Paths in modules your rules already use rank first, then the most relevant, verified and OpenConfig ones. Each result shows its status on every discovered software version. Tick the paths, then **Continue** opens Golden Config's rule form with all of them in **Config to Match**. The button is disabled, with the reason, without permission to add compliance rules and view YANG schemas.

    Each CLI line gets a table of matches. The expand button at the start of a row shows the path's description, kind, type, module and schema; the icon in the **Module** column opens the source of the module that defines the path, as compiled by the newest schema that has it. The **Match** column carries badges. **Lab-verified mapping**: the app's catalog maps this CLI to this path, and the mapping was proven on the SR Linux lab. **Name or description match**: words of your CLI line match the path's node names or its YANG description, so check it before you use it. **Module in your rules**: your rules on this platform already check paths in the path's module, so the match ranks first. **Configured**, **Not configured**, **Read failed**, **Not in release** and **In release** come from the schema, as the [YANG schema page](../models/yangschema.md#rule-path-status) explains.

When a rule on a YANG platform is saved, the app checks each path against the platform's schemas. A path that is not found is refused with the closest matching paths, and a list path that needs keys says so. Before the first discovery there is no schema, so nothing is checked.

Golden Config allows one rule per feature and platform. Put several paths on separate lines of one rule when they belong to one feature.

## Validating Intended Data

Compliance validates each rule's intended data against the device's schema before comparing it. Unknown nodes, read-only nodes and values of the wrong type become the result's message, such as "leaf `timeout` under `/system/ssh-server/config`: 99999 is out of range". Constraints that need the full configuration (mandatory nodes, `must`, leafrefs) are not checked.

## Fixing Drift with Config Plans

Each non-compliant YANG result's remediation is the changes that would make the device match. Golden Config's **Generate Config Plans** job, with plan type **Remediation**, gathers them into a plan per device. Changes the app cannot make are listed as comments with the reason: intended data that is not valid, values that hold secrets, and paths the release does not have.

Golden Config deploys only approved plans. Change a plan's status to **Approved**, then run **Deploy Config Plans**. Each device's changes are applied in one transaction: one gNMI Set, or a NETCONF candidate commit with confirmed commit. If anything fails, the device is left unchanged. Run backup and compliance afterwards to confirm.

We recommend an approval workflow on the **Deploy Config Plans** job as well, so that a second person approves each deployment. `invoke lab-up` creates one for the lab.

The device validates each transaction as a whole. If a change refers to configuration that is not on the device and is not in the plan, the device rejects the whole transaction. On SR Linux, an NTP server's `key-id` refers to an NTP key, which holds a secret and so is never deployed. Configure the referenced items on the device first, or leave the dependent features out of the plan.

## Using the Control Pack

The app ships a control pack for each supported network driver in `nautobot_golden_config_extension_yang/catalog/pack/`, laid out as a Git repository:

- `golden_config/compliance_features/` and `golden_config/compliance_rules/`: Golden Config properties with a feature and a JSON rule per control;
- `nokia_srl.j2` and `snippets/nokia_srl/`: the intended template, with one snippet per control.

To use it with your own devices:

1. Copy the pack into a Git repository and add it in Nautobot with the provided contents **Golden Config properties** and **jinja templates**. The sync creates the features and rules for every platform with network driver `nokia_srl`.
2. Point your Golden Config setting's Jinja template path at `{{ obj.platform.network_driver }}.j2`.
3. Describe your baseline in a `security_baseline` config context, as `lab/golden-config/config_context.yml` does.
4. In **Golden Config > Remediation Settings**, add a setting for the platform with type **CUSTOM_REMEDIATION**, so config plans can be generated.
5. Run **Discover YANG Schemas**, then Golden Config's jobs.

The controls the SR Linux pack does not check over YANG:

| Control | Why |
| ------- | --- |
| `telnet-disabled` | SR Linux has no Telnet server. |
| `legacy-services-disabled` | SR Linux has no IP source-route or similar legacy services. |

## Use-cases and Common Workflows

- **Security baseline compliance**: check SSH, AAA, NTP, syslog and SNMP settings through YANG paths in Golden Config's compliance views.
- **Upgrade pre-flight**: before moving devices to a new software version, see the paths that change and validate their intended data against the target version.
- **Controlled remediation**: review the exact changes in a config plan, approve it, and apply it in one transaction.
