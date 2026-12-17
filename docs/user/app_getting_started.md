# Getting Started with the App

This guide takes you from an installed app to YANG compliance results on two Nokia SR Linux lab devices, then to fixing the drift through a Golden Config config plan. Apart from discovery, every job you run is one of Golden Config's own. You never write Python or YANG.

## Install the App

Follow the [Installation Guide](../admin/install.md). Besides enabling the app, it adds three Golden Config settings that hand SR Linux to the app: the custom dispatcher, the custom compliance function and the custom remediation function.

## Step 1 – Start the Lab

The quickest way to try the app is the development environment with its SR Linux lab, which needs only Docker:

1. Follow the [Development Environment](../dev/dev_environment.md) guide to build and start Nautobot, and set `NAUTOBOT_YANG_LAB_USERNAME` and `NAUTOBOT_YANG_LAB_PASSWORD` in `development/creds.env`.
2. Run `invoke lab-up`. It deploys `srl1` (an older SR Linux release) and `srl2` (the current one) with containerlab and creates in Nautobot:
    - the Location, Platform (network driver `nokia_srl`), Software Versions, Devices, management IPs and Secrets Group;
    - three Git repositories served by a lab Git server: backups, intended, and the **YANG Lab Control Pack**, which provides Golden Config properties (a compliance feature and a JSON rule per control) and the Jinja templates;
    - a Golden Config setting named "YANG Lab", scoped to the lab devices;
    - a config context with the security baseline the devices should meet;
    - a custom remediation setting for the platform;
    - an approval workflow for Golden Config's **Deploy Config Plans** job;
    - and it enables the jobs the lab uses, since Nautobot installs jobs disabled.

The lab devices start without the baseline, so the first compliance run shows drift. That is the point: you get something to fix.

## Step 2 – Discover the Schemas

Run the job **Discover YANG Schemas** for the lab's two software versions. For each version, it asks one device which YANG modules it supports and picks the protocol (gNMI, then NETCONF, then RESTCONF). It fetches the modules the rules and the control catalog need, and compiles them. It then reads every rule path once to check that the device returns data there.

When it finishes, open a Software Version and choose the **YANG** tab. It shows the schema, the status of each rule path and a browser of the schema's paths:

- **verified**: the device returned configuration at the path.
- **empty**: the path is valid, but nothing is configured there yet.
- **error**: the device rejected the read; the reason is shown.
- **not in schema**: this release does not have the path. On the lab, the older release has no `ntp-keys`.

## Step 3 – Run Golden Config

Run Golden Config's **Execute All Golden Configuration Jobs - Multiple Device** for the lab devices. You can also run **Backup Configurations**, **Generate Intended Configurations** and **Perform Configuration Compliance** one after the other:

- The backup reads each rule path over the device's protocol, normalizes the data with libyang and masks secrets, then stores one JSON document per device. A path the device's release does not have is left out with a warning.
- The intended job renders the pack's template from the `security_baseline` config context.
- Compliance validates the intended data against the device's schema and compares it with the backup. Defaults, list order and module prefixes do not cause false non-compliance.

Open **Golden Config > Config Compliance** to see the results. A YANG result shows the actual and intended JSON and what is missing or extra. When the intended data is invalid, or the release does not have the path, the result says so in plain language.

## Step 4 – Fix the Drift

The remediation of each non-compliant YANG result is the set of changes that would make the device match, one JSON change per line. Fixing drift uses Golden Config's config plans:

1. Run **Generate Config Plans** with plan type **Remediation** for a device and the features you want to fix. The plan starts as **Not Approved**.
2. Review the plan. When it is right, change its status to **Approved**. Golden Config refuses to deploy a plan that is not approved.
3. Run **Deploy Config Plans** for the plan. The app applies all of its changes in one transaction (a gNMI Set, or a NETCONF commit), so the device is left unchanged if any change fails.
4. Run backup and compliance again: the fixed features are now compliant.

Changes that hold secrets are never deployed. The secrets are masked in Nautobot, so the plan lists them as comments with the reason instead.

## Step 5 – Add Your Own Rule

To check something the pack does not cover, open **Golden Config > YANG > CLI-to-Path Finder**, choose the platform and enter the CLI line you would have used, such as `set / system ntp server 192.0.2.1`. Pick a path from the ranked results and click **Create Rule**. It opens Golden Config's compliance rule form already filled in. When you save it, the app checks the path against the platform's schemas and suggests the closest paths if it is not found.

Then add a snippet for the rule to your Jinja repository and run discovery again, so the new path is read and verified.

## What Are the Next Steps?

- Read [Using the App](app_use_cases.md) for upgrade impact and pre-flight checks before a software upgrade.
- To use the pack with your own devices, see [Using the Control Pack](app_use_cases.md#using-the-control-pack).
