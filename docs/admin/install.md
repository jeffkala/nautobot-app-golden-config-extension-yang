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

Nautobot workers need network access to managed devices over gNMI and/or NETCONF, and HTTPS access to GitHub for public YANG catalogs. See [External Interactions](../user/external_interactions.md).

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
- Append the `"nautobot_golden_config_extension_yang"` dictionary to the `PLUGINS_CONFIG` dictionary and override any defaults.

```python
# In your nautobot_config.py
PLUGINS = ["nautobot_plugin_nornir", "nautobot_golden_config", "nautobot_golden_config_extension_yang"]

PLUGINS_CONFIG = {
    "nautobot_plugin_nornir": {
        "nornir_settings": {
            "credentials": "nautobot_plugin_nornir.plugins.credentials.nautobot_secrets.CredentialsNautobotSecrets",
        },
    },
    "nautobot_golden_config_extension_yang": {},
}
```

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

The app has no settings in version `0.1.0a0`.
