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

## Pre-flight of Intended Data

Before an upgrade, run the **Pre-flight YANG Intended Data** job with the devices and the target software version. It validates each device's Golden Config intended configuration, which must be RFC 7951 JSON, against the target version's schema set (for the platform's default protocol). Each top-level member, such as `openconfig-system:system`, is validated when its module is in the schema set; other members are listed as out of scope. Unknown nodes, read-only nodes and values of the wrong type fail the job, with one log line per error. Constraints that need the full configuration (mandatory nodes, `must`, leafrefs) are not checked. The job reads only Nautobot data.

## Use-cases and common workflows

- **Security baseline compliance**: enforce controls such as SSH, AAA, NTP, syslog and SNMP settings through YANG paths, with results shown next to existing CLI rules.
- **Upgrade pre-flight**: before moving a device to a new software version, list the YANG paths that are added, removed or deviated and validate intended data against the target version.

## Screenshots

Screenshots will be added with the first user-facing views.
