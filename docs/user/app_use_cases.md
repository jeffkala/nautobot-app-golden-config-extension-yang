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

## Use-cases and common workflows

- **Security baseline compliance**: enforce controls such as SSH, AAA, NTP, syslog and SNMP settings through YANG paths, with results shown next to existing CLI rules.
- **Upgrade pre-flight**: before moving a device to a new software version, list the YANG paths that are added, removed or deviated and validate intended data against the target version.

## Screenshots

Screenshots will be added with the first user-facing views.
