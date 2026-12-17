# Installing the App in Nautobot

Here you will find detailed instructions on how to **install** and **configure** the App within your Nautobot environment.

## Prerequisites

- The app is compatible with Nautobot 3.2.11 and higher, on Python 3.11 and higher.
- [Golden Config](https://docs.nautobot.com/projects/golden-config/en/latest/) 3.1.0 or higher and [nautobot-plugin-nornir](https://docs.nautobot.com/projects/plugin-nornir/en/latest/) 3.4.0 or higher must be installed and enabled.
- The libyang C library 3.x and its headers must be installed on every Nautobot host before installing the app (Debian/Ubuntu: `apt install libyang-dev`).
- Databases supported: PostgreSQL, MySQL

!!! note
    Please check the [dedicated page](compatibility_matrix.md) for a full compatibility matrix and the deprecation policy.

### Access Requirements

Nautobot workers need network access to managed devices over gNMI, NETCONF or RESTCONF. See [External Interactions](../user/external_interactions.md).

## Install Guide

!!! note
    Apps can be installed from the [Python Package Index](https://pypi.org/) or locally. See the [Nautobot documentation](https://docs.nautobot.com/projects/core/en/stable/user-guide/administration/installation/app-install/) for more details. The pip package name for this app is [`nautobot-app-golden-config-extension-yang`](https://pypi.org/project/nautobot-app-golden-config-extension-yang/).

The app is available as a Python package via PyPI and can be installed with `pip`:

```shell
pip install nautobot-app-golden-config-extension-yang
```

To ensure Golden Config – YANG Extension is automatically re-installed during future upgrades, create a file named `local_requirements.txt` (if not already existing) in the Nautobot root directory (alongside `requirements.txt`) and list the `nautobot-app-golden-config-extension-yang` package:

```shell
echo nautobot-app-golden-config-extension-yang >> local_requirements.txt
```

Once installed, the app needs to be enabled in your Nautobot configuration. The following block of code below shows the additional configuration required to be added to your `nautobot_config.py` file:

- Make sure `"nautobot_plugin_nornir"` and `"nautobot_golden_config"` are in the `PLUGINS` list, then append `"nautobot_golden_config_extension_yang"`.
- Append the `"nautobot_golden_config_extension_yang"` dictionary to the `PLUGINS_CONFIG` dictionary.
- In Golden Config's settings, map each YANG platform's network driver to the app's dispatcher, and set the custom compliance and remediation functions. A platform whose driver is mapped is a YANG platform: its JSON rules hold YANG paths.

```python
# In your nautobot_config.py
PLUGINS = ["nautobot_plugin_nornir", "nautobot_golden_config", "nautobot_golden_config_extension_yang"]

PLUGINS_CONFIG = {
    "nautobot_plugin_nornir": {
        "nornir_settings": {
            "credentials": "nautobot_plugin_nornir.plugins.credentials.nautobot_secrets.CredentialsNautobotSecrets",
        },
    },
    "nautobot_golden_config": {
        "custom_dispatcher": {"nokia_srl": "nautobot_golden_config_extension_yang.dispatcher.NokiaSrlYang"},
        "get_custom_compliance": "nautobot_golden_config_extension_yang.compliance.get_custom_compliance",
        "get_custom_remediation": "nautobot_golden_config_extension_yang.remediation.get_custom_remediation",
    },
    "nautobot_golden_config_extension_yang": {},
}
```

!!! note
    Golden Config calls `get_custom_compliance` for every rule with custom compliance on; the app hands rules that are not on a YANG platform back to Golden Config's built-in comparison, so existing rules are unaffected. Golden Config calls `get_custom_remediation` only for platforms whose remediation setting has type **CUSTOM_REMEDIATION**; add one for each YANG platform.

Once the Nautobot configuration is updated, run the Post Upgrade command (`nautobot-server post_upgrade`) to run migrations and clear any cache:

```shell
nautobot-server post_upgrade
```

Then restart (if necessary) the Nautobot services which may include:

- Nautobot
- Nautobot Workers
- Nautobot Scheduler

```shell
sudo systemctl restart nautobot nautobot-worker nautobot-scheduler
```

## App Configuration

The app has no settings of its own in version `0.1.0a0`.

### Device Verification

By default the app does not verify device identity: gNMI and RESTCONF accept any certificate, and NETCONF accepts any SSH host key. Turn verification on per device, the same way nautobot-plugin-nornir sets per-device connection options for `netmiko` or `napalm`: under `connection_options` in its `PLUGINS_CONFIG` for every device, or in a device's config context.

| Connection option | `extras` keys |
| ----------------- | ------------- |
| `gnmi` | `verify`: `true` checks that the certificate chains to a trusted CA and names the device's primary IP address. `ca_file`: PEM file of the CAs that sign device certificates; leave it out to use the system trust store of the Nautobot workers. |
| `netconf` | `hostkey_verify`: `true` checks the SSH host key. `known_hosts_file`: OpenSSH `known_hosts` file; leave it out to use `~/.ssh/known_hosts` of the user the workers run as. NETCONF on port 830 is recorded as `[address]:830`, which `ssh-keyscan -p 830 <address>` prints. |
| `restconf` | `verify` and `ca_file`, as for `gnmi`. |

To turn it on per device, let config context override the connection options:

```python
PLUGINS_CONFIG = {
    "nautobot_plugin_nornir": {
        "use_config_context": {"connection_options": True},
        # ...
    },
}
```

Then add a config context for the devices, or for a location, role or other group of them:

```json
{
    "nautobot_plugin_nornir": {
        "connection_options": {
            "gnmi": {"extras": {"verify": true, "ca_file": "/opt/nautobot/trust/device-ca.pem"}},
            "netconf": {"extras": {"hostkey_verify": true, "known_hosts_file": "/opt/nautobot/trust/known_hosts"}}
        }
    }
}
```

!!! note
    Like nautobot-plugin-nornir, the app takes each protocol's entry whole: a config context entry for `gnmi` replaces the `gnmi` entry from `PLUGINS_CONFIG`; it does not merge into it. An unknown `extras` key fails the connection with a message that lists the keys it takes.

!!! warning
    Without verification, anyone who can intercept the management traffic can pose as a device and receive its credentials. Turn verification on for devices as their certificates and host keys are in place.
