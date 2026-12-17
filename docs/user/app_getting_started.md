# Getting Started with the App

This guide takes you from an installed app to YANG compliance results on two Nokia SR Linux lab devices, then to accepting or fixing the drift it finds. Every step runs from the Nautobot UI; you never write Python or YANG.

## Install the App

To install the App, follow the instructions in the [Installation Guide](../admin/install.md). The app needs Golden Config and Nautobot Plugin Nornir, and both are installed with it.

To compare SR Linux configuration with CLI rules as well as YANG rules, add this to `nautobot_config.py`. netutils has no SR Linux configuration parser, and its generic `linux` parser sections SR Linux `info flat` output correctly:

```python
NETWORK_DRIVERS = {"netutils_parser": {"nokia_srl": "linux"}}
```

## Step 1 – Start the Lab

The quickest way to try the app is the development environment with its SR Linux lab, which needs only Docker:

1. Follow the [Development Environment](../dev/dev_environment.md) guide to build and start Nautobot, and set `NAUTOBOT_YANG_LAB_USERNAME` and `NAUTOBOT_YANG_LAB_PASSWORD` in `development/creds.env`.
2. Run `invoke lab-up`. It deploys `srl1` and `srl2` with containerlab and creates in Nautobot:
    - the Location, Platform (`nokia_srl`), Software Versions, Devices, management IPs and Secrets Group;
    - three Git repositories (backups, intended, Jinja templates) served by a lab Git server;
    - a Golden Config setting named "YANG Lab" with a SoT query, scoped to the lab devices;
    - a config context with the security baseline the devices should meet, and two CLI rules (`system-name`, `system-information`).

The lab devices start without the baseline, so the first compliance run shows drift. That is the point: you get something to accept or fix.

## Step 2 – Discover the Devices' Schemas

Open **Jobs**, enable the app's jobs (Nautobot installs jobs disabled), and run **Discover YANG Schemas** for `srl1` and `srl2`. The job asks each device which YANG modules it supports, fetches the ones the control catalog needs, compiles them and binds the result to the device's software version.

When it finishes, open a Software Version and choose the **YANG** tab: you see the schema set, its modules and the tracked paths. Then run **Verify YANG Tracked Paths** to probe each tracked path on a device. A verified path is one the device actually returned data for.

## Step 3 – Import the Control Pack

Open **Golden Config > YANG > Control Coverage** and pick the SR Linux platform. Each security control is listed with how it is enforced: an OpenConfig path, a native path, CLI, or not applicable to this platform.

Run the job **Import YANG Control Pack** for the SR Linux platform. It creates a Golden Config compliance feature and a YANG rule for every mapped control. Rules you already have are left alone unless you tick **Overwrite**.

To add a rule the pack does not cover, open **Golden Config > YANG > CLI-to-Path Finder**, paste the CLI line you would have used (for example `set / system ntp server 192.0.2.1`), and pick a path from the ranked results. **YANG Rules > Create** turns a path into a rule, and suggests paths as you type.

## Step 4 – Check the Intended Data

Run Golden Config's **Generate Intended Configurations** job for the lab devices. For each YANG rule it renders a Jinja snippet from the app's snippet pack into the intended repository.

Then run **Validate YANG Intended Data**. It validates each intended document against the device's schema and explains problems in plain language, for example "leaf `timeout` under `/system/ssh-server/config`: 99999 is out of range (allowed 0..86400)." Before an upgrade, pick a **Target software version** to validate against the new release instead.

## Step 5 – Run Compliance

Run Golden Config's **Backup Configurations** job, then **Perform Configuration Compliance**. YANG rules back up their path over gNMI or NETCONF and normalize the data with libyang: defaults, list order and module prefixes do not cause false non-compliance, and secrets are masked before storage. The CLI rules back up and compare `info flat` output on the same devices.

Open **Golden Config > Config Compliance** to see the results, YANG and CLI features side by side. A YANG result shows the actual and intended JSON and what is missing or extra.

## Step 6 – Accept or Fix the Drift

For each non-compliant result you have two choices:

- **Accept it.** On the compliance result page, click **Accept Drift**, give the reason (a change ticket, a risk decision) and an expiry date. The app records you as the person who accepted it. The acceptance covers the drift exactly as it is now; if the drift changes or the acceptance expires, the result counts as unaccepted again.
- **Fix it.** If the baseline is wrong, change the intended data. If the device is wrong, run **Remediate YANG Drift** for the device with **Dry run** ticked: the job log shows the exact gNMI or NETCONF payload per device and a payload digest. To push, run it again with dry run off and that digest. The run waits for approval, then applies each protocol's changes in one transaction (a gNMI Set, or a NETCONF confirmed commit) and leaves the device unchanged if anything fails. Then run backup and compliance again.

**Golden Config > YANG > Drift Report** shows compliant results, accepted drift and unaccepted drift apart, with who accepted each one, why, and until when.

> _Note: The push needs an approval workflow. In **Approvals > Approval Workflow Definitions**, add one for the Scheduled Job model with the constraint `{"job_model__job_class_name": "RemediateYangDrift"}` and a stage with your approvers. `invoke lab-up` creates it for the lab._

## What Are the Next Steps?

- Read [Using the App](app_use_cases.md) for upgrade impact, module adoption and pre-flight checks before a software upgrade.
- To use the snippet pack with your own devices, copy `nautobot_golden_config_extension_yang/catalog/snippets/` into your Golden Config Jinja repository and describe your baseline in a `security_baseline` config context, as `lab/golden-config/config_context.yml` does.
