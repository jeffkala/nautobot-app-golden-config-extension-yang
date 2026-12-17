# Using the App

This document describes common use-cases and scenarios for this App.

## General Usage

The app adds YANG-specific steps to the usual Golden Config workflow: discover and adopt modules for a software version, point compliance rules at YANG paths, then run Golden Config backup, intended and compliance jobs as usual.

## Discovering YANG Schemas

Run the **Discover YANG Schemas** job (Jobs > Golden Config – YANG). Like every Nautobot job it is installed disabled; enable it first. Select devices, software versions, or both. For each software version the job reads one device:

1. It lists the modules the device advertises over NETCONF and gNMI, using the device's Secrets Group through the nautobot-plugin-nornir credentials class configured for Golden Config.
2. It fetches the source of the modules the control catalog needs, compiles them with the device's features and deviations, and records which catalog paths the version supports as tracked paths.
3. It binds the result to the software version, creates module adoptions, and sets the platform's default protocol.

The job only reads from devices. Running it again for a version whose module set has not changed does nothing; select **Force** to fetch and compile again anyway. Results are under Golden Config > YANG; see the [data models](../models/schemaset.md) for what each record means.

## Reviewing Modules on the YANG Tab

Each Software Version gets a **YANG** tab. It lists the schema sets bound to the version, one per protocol, with compile status and tracked path count. **Show Modules** picks which set the rest of the tab describes.

- **Modules**: the catalog modules and their deviation modules, with adoption status. Select rows and click **Adopt Selected** or **Ignore Selected**; the app records who changed the status and when. This needs the change permission on module adoptions. A module whose source changed since the previous version arrives as **Needs Review**, with the path differences in its review detail.
- **Paths**: a tree of every schema path of the adopted modules, with each node's kind and leaf type; nodes marked *state* are read-only. Use the search box to list every path of the set containing a string, adopted or not. The tree is built from the stored module sources when you open the tab and cached by fingerprint; it is not stored in the database.
- **Upgrade Impact**: links to the impact report between this set and the other versions of the platform.

## Verifying Tracked Paths

Discovery records which catalog paths the schema supports. Whether the device holds data at a path is a separate question. The **Verify YANG Tracked Paths** job reads each tracked path from one device per selected software version, over each bound protocol, and sets its status:

- **verified**: the device returned configuration at the path.
- **empty**: the path is valid but nothing is configured there, such as NTP keys on a device without NTP authentication.
- **error**: the device rejected the request or could not be reached; the reason is in the tracked path's detail.

The job uses configuration Gets only.

## Upgrade Impact Report

Open a schema set and its **Upgrade Impact** tab, or follow a link from the YANG tab, then choose the schema set to compare with (same platform and protocol). The report shows:

- **Catalog Controls**: for each control, whether its path is unchanged, changed (with the paths added, removed or changed in type below it), added, removed, or not supported by either version.
- **Same Revision, Different Source**: modules whose revision date is the same in both versions but whose source differs. Revision dates alone would hide these changes.
- **Newly Deviated Modules**: deviations present only in the target.
- **Affected YANG Rules** and **Modules Needing Review** in the target set, with the number of devices on the source version.

## Creating YANG Rules

A Golden Config `yang` rule holds one RESTCONF path in its match config. There are three ways to get them, none of which needs YANG knowledge:

- **Import YANG Control Pack** (job): creates a compliance feature and YANG rule for every catalog control mapped for the platform's network driver. **Golden Config > YANG > Control Coverage** shows, per platform, which controls use an OpenConfig path, a native path, CLI, or do not apply. Existing rules of another type are never replaced; existing YANG rules are pointed at the pack's path only with **Overwrite**.
- **CLI-to-Path Finder** (**Golden Config > YANG > CLI-to-Path Finder**): enter a CLI line, such as `set / system ntp server 192.0.2.1`, or keywords. Reviewed lab mappings come first, then matches from the platform's discovered schema. Between equally relevant paths, verified ones and OpenConfig ones rank higher. Each result links to **Create YANG Rule**.
- **Create YANG Rule** (button on **YANG Rules**): pick the platform, an existing or new feature, and a path; the path field suggests schema paths as you type. A path the schema set does not contain is refused. A path no device has returned data for is refused unless you tick **Allow an unverified path**. Creating a rule needs the add permission on YANG rule extensions and Golden Config compliance rules, plus on compliance features for a new feature; object permission constraints, such as a platform limit, apply to each object created.

Golden Config allows one rule per feature and platform, so a feature uses exactly one path per platform.

## Validating Intended Data

Golden Config's intended job renders each YANG rule's Jinja template into its own JSON file. The **Validate YANG Intended Data** job checks each of those documents against the device's schema set, or against a **Target software version** before an upgrade. Unknown nodes, read-only nodes and values of the wrong type fail the job with a readable message per error, such as "leaf `timeout` under `/system/ssh-server/config`: 99999 is out of range". Rules whose document has not been rendered are listed. Constraints that need the full configuration (mandatory nodes, `must`, leafrefs) are not checked. The job reads only Nautobot and the intended repository.

## Accepting Drift

A non-compliant result of any rule type can be accepted as a documented exception: click **Accept Drift** on the compliance result, then give a reason and an expiry date. The app records who accepted it. An acceptance covers the drift as it was; if the drift changes or the date passes, the result counts as unaccepted again. **Golden Config > YANG > Drift Report** shows compliant results, accepted drift and unaccepted drift separately. See [Drift Acceptance](../models/driftacceptance.md).

## Remediating YANG Drift

The **Remediate YANG Drift** job makes non-compliant YANG rules match their intended data.

1. Run it with **Dry run** ticked for the devices (and optionally features). The log shows, per device, the exact gNMI SetRequest or NETCONF `<config>` payloads and a payload digest; the payloads are also attached to the job result. Nothing is sent to devices.
2. Run it again with dry run off and the digest. The run waits for approval from the approvers in the approval workflow definition for this job. Without an approved run, or if the payloads changed since the dry run, the job refuses to push.
3. Once approved, each protocol's changes are applied in one transaction: one gNMI Set, or a NETCONF candidate commit with confirmed-commit that reads the configuration back before confirming. If anything fails, the transaction is not applied.

Rules that ignore paths, have invalid intended data, or hold credentials (masked or not) are not remediated; the log gives the reason. Credentials never appear in the payloads the job logs and stores. The job plans only devices the user running it may change; others are logged and skipped. Run Golden Config backup and compliance afterwards to confirm.

The device validates each transaction as a whole. If a remediated rule refers to configuration that another rule holds and that rule is not remediated, the device rejects the whole transaction and nothing changes. For example, on SR Linux an NTP server's `key-id` refers to an NTP key, and an authentication method `tacacs` refers to the TACACS server group; both of those rules hold masked secrets, so they are skipped. The job log shows the device's error. Configure the referenced items on the device first, or leave the dependent features out with the **Features** field.

## Importing a STIG Benchmark

The **Import Benchmark (STIG XCCDF)** job reads a DISA STIG XCCDF file (the `*-xccdf.xml` in the STIG zip). It attaches `draft_controls.yml`: configuration rules with their STIG check and fix text, ready for you to write the platform CLI and map on the lab with `invoke lab-map-controls`; and operational-state or manual rules listed separately. It creates nothing in Nautobot.

## Use-cases and common workflows

- **Security baseline compliance**: enforce controls such as SSH, AAA, NTP, syslog and SNMP settings through YANG paths, with results shown next to existing CLI rules.
- **Upgrade pre-flight**: before moving a device to a new software version, list the YANG paths that are added, removed or deviated and validate intended data against the target version.
- **Controlled remediation**: review the exact payloads, get them approved, and push them transactionally.

## Screenshots

Screenshots will be added with the first user-facing views.
