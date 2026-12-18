# Getting Started with the App

This guide starts where you are after installing the app: Nautobot already has your devices, and nothing is set up yet for Golden Config or YANG. It takes you to YANG compliance results, then to fixing the drift through a Golden Config config plan. Apart from discovery, every job you run is one of Golden Config's own. You never write Python or YANG.

## What You Need

- The app installed as the [Installation Guide](../admin/install.md) describes. Besides enabling the app, it adds three Golden Config settings that hand YANG platforms to the app: the custom dispatcher, the custom compliance function and the custom remediation function.
- Devices that Nautobot can reach, each with:
    - a platform whose network driver is `nokia_srl`;
    - a software version;
    - a primary IPv4 address;
    - a secrets group with a username and a password, which nautobot-plugin-nornir uses for every gNMI and NETCONF connection.

> _Note: To try the app without your own devices, use the development environment's SR Linux lab. Follow the [Development Environment](../dev/dev_environment.md) guide, set `NAUTOBOT_YANG_LAB_USERNAME` and `NAUTOBOT_YANG_LAB_PASSWORD` in `development/creds.env`, and run `invoke lab-up`. It deploys `srl1` (an older SR Linux release) and `srl2` (the current one), creates the inventory above and does all of Step 1 for you, so you can go straight to Step 2. The lab devices start without the security baseline, so the first compliance run has drift to fix._

## Step 1 – Set Up Golden Config for YANG

Golden Config does the backup, intended, compliance and remediation work, so most of the setup is Golden Config's own. In the Nautobot UI:

1. **Intended data.** Add a config context under the `security_baseline` key with the settings your devices should have, and assign it to them. The lab's `lab/golden-config/config_context.yml` is a complete example.
2. **Git repositories.** Add three repositories:
    - one that provides **backup configs**;
    - one that provides **intended configs**;
    - the **control pack**, which provides **Jinja templates** and **Golden Config properties**. When it syncs, Golden Config creates a compliance feature and a JSON rule for each security control of the platform. See [Using the Control Pack](app_use_cases.md#using-the-control-pack) for what the pack contains.
3. **GraphQL query.** Add the query that feeds the intended template. The pack's template needs the hostname, the config context and the platform's network driver:

    ```graphql
    query ($device_id: ID!) {
      device(id: $device_id) {
        hostname: name
        config_context
        location { name }
        platform { network_driver }
      }
    }
    ```

4. **Golden Config setting.** Scope it to your devices with a dynamic group, and set:
    - the backup and intended repositories, with the path template `{{ obj.name }}.cfg`;
    - the control pack as the Jinja repository, with the path template `{{ obj.platform.network_driver }}.j2`;
    - the GraphQL query above as the SoT aggregation query.
5. **Remediation setting.** Add one for the platform with the type **CUSTOM_REMEDIATION**. The app provides that remediation.
6. **Jobs.** Nautobot installs jobs disabled. Enable **Discover YANG Schemas**, **Discover This Version** and the Golden Config jobs you will run: **Execute All Golden Configuration Jobs - Multiple Device** (or **Backup Configurations**, **Generate Intended Configurations** and **Perform Configuration Compliance**), **Generate Config Plans** and **Deploy Config Plans**. Then enable the **Discover YANG Schema** Job Button under **Jobs > Job Buttons**. The app creates it disabled, because Nautobot does not allow an enabled button for a disabled job.

Two settings are optional:

- **Device verification.** gNMI TLS verification and NETCONF host-key checks are off by default. Turn them on per device with a config context, as described in [Device Verification](../admin/install.md#device-verification). The lab's `lab/connection_options.yml` is an example.
- **Deploy approval.** To require an approval before any deployment runs, add a Nautobot approval workflow for the **Deploy Config Plans** job. The lab creates one.

## Step 2 – Discover the Schemas

Open a Software Version and click **Discover YANG Schema**, or run the job **Discover YANG Schemas** for several software versions at once. For each version, discovery asks one device which YANG modules it supports and picks the protocol (gNMI, then NETCONF, then RESTCONF). It reads the module list in any of the standard forms: the YANG library (RFC 8525 or the older RFC 7895), or, over NETCONF, the modules the device lists when the session opens. It stores the source of every module the device serves, compiles the whole release and stores its config paths with their descriptions. It then reads every rule path once to check that the device returns data there.

When it finishes, choose the version's **YANG** tab. It shows the schema, the status of each rule path and the release's config paths:

- **Configured**: the device returned configuration at the path.
- **Not configured**: the release has the path, but nothing is configured there yet.
- **Read failed**: the device rejected the read; the reason is shown.
- **Not in release**: this release does not have the path. On the lab, the older release has no `ntp-keys`.

The [YANG schema page](../models/yangschema.md#rule-path-status) explains each status, including **In release**.

## Step 3 – Run Golden Config

Run Golden Config's **Execute All Golden Configuration Jobs - Multiple Device** for your devices. You can also run **Backup Configurations**, **Generate Intended Configurations** and **Perform Configuration Compliance** one after the other:

- The backup reads each rule path over the device's protocol, normalizes the data with libyang and masks secrets, then stores one JSON document per device. A path the device's release does not have is left out with a warning.
- The intended job renders the pack's template from the `security_baseline` config context.
- Compliance validates the intended data against the device's schema and compares it with the backup. Defaults, list order and module prefixes do not cause false non-compliance.

Open **Golden Config > Config Compliance** for every device, or a device's **Configuration Compliance** tab for one. A YANG result shows the actual and intended JSON and what is missing or extra. When the intended data is invalid, or the release does not have the path, the result says so in plain language.

## Step 4 – Fix the Drift

The remediation of each non-compliant YANG result is the set of changes that would make the device match, one JSON change per line. Fixing drift uses Golden Config's config plans:

1. Run **Generate Config Plans** with plan type **Remediation** for a device and the features you want to fix. The plan starts as **Not Approved**.
2. Review the plan. When it is right, change its status to **Approved**. Golden Config refuses to deploy a plan that is not approved.
3. Run **Deploy Config Plans** for the plan. The app applies all of its changes in one transaction (a gNMI Set, or a NETCONF commit), so the device is left unchanged if any change fails.
4. Run backup and compliance again: the fixed features are now compliant.

Changes that hold secrets are never deployed. The secrets are masked in Nautobot, so the plan lists them as comments with the reason instead.

## Step 5 – Add Your Own Rule

To check something the pack does not cover, open **Golden Config > Compliance Rules** and click **Add YANG Rule from CLI**. Choose the platform and the compliance feature, and enter the CLI lines you would have used, one per line, such as `set / system ssh-server mgmt timeout 600`. Tick the paths the rule should check from each line's ranked results, then click **Continue**. Golden Config's compliance rule form opens with the platform, feature and paths filled in. When you save it, the app checks the paths against the platform's schemas and suggests the closest paths for one it does not find.

Then add a snippet for the rule to your Jinja repository and run discovery again, so the new paths are read and verified. Discovery fetches nothing new for this: the schema already has every config path of the release.

## What Are the Next Steps?

- Read [Using the App](app_use_cases.md) for upgrade impact and pre-flight checks before a software upgrade.
- To use the pack with your own devices, see [Using the Control Pack](app_use_cases.md#using-the-control-pack).
