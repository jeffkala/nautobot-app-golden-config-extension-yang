# Golden Config – YANG Extension

<p align="center">
  <img src="https://raw.githubusercontent.com/jeffkala/nautobot-app-golden-config-extension-yang/develop/docs/images/icon-golden-config-extension-yang.png" class="logo" height="200px">
  <br>
  <a href="https://github.com/jeffkala/nautobot-app-golden-config-extension-yang/actions"><img src="https://github.com/jeffkala/nautobot-app-golden-config-extension-yang/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="https://nautobot-app-golden-config-extension-yang.readthedocs.io/en/latest/"><img src="https://readthedocs.org/projects/nautobot-app-golden-config-extension-yang/badge/"></a>
  <a href="https://pypi.org/project/nautobot-app-golden-config-extension-yang/"><img src="https://img.shields.io/pypi/v/nautobot-app-golden-config-extension-yang"></a>
  <a href="https://pypi.org/project/nautobot-app-golden-config-extension-yang/"><img src="https://img.shields.io/pypi/dm/nautobot-app-golden-config-extension-yang"></a>
  <br>
  An <a href="https://networktocode.com/nautobot-apps/">App</a> for <a href="https://nautobot.com/">Nautobot</a>.
</p>

## Overview

Golden Config – YANG Extension adds model-driven (YANG) configuration compliance to [Nautobot Golden Config](https://docs.nautobot.com/projects/golden-config/en/latest/). It discovers which YANG modules each software version actually supports, lets you adopt the modules you care about, and points Golden Config compliance rules at YANG paths instead of CLI sections. Configuration is retrieved over gNMI or NETCONF, normalized to RFC 7951 JSON with libyang, validated against the device's exact schema, and compared by Golden Config, so results show up in the same compliance views as CLI rules.

The app is built for network engineers, not YANG developers: no model repositories to manage, no YANG to write, native and OpenConfig models treated equally, and normalization that ignores defaults and list order so diffs only show real drift. Golden Config is a hard dependency; this app adds only the YANG-specific parts.

Device I/O, discovery and normalization live in [`yang-adapters`](https://github.com/jeffkala/nautobot-app-golden-config-extension-yang/tree/develop/yang-adapters), a plain Python library in this repository with no Nautobot dependency.

> **Note:** The app is in early development (version `0.1.0a0`). The scaffolding, library skeleton and SR Linux lab are in place; discovery, adoption and compliance arrive in the next phases. See the [Release Notes](https://nautobot-app-golden-config-extension-yang.readthedocs.io/en/latest/admin/release_notes/).

## Documentation

Full documentation for this App can be found on [Read the Docs](https://nautobot-app-golden-config-extension-yang.readthedocs.io/en/latest/):

- [User Guide](https://nautobot-app-golden-config-extension-yang.readthedocs.io/en/latest/user/app_overview/) - Overview, Using the App, Getting Started.
- [Administrator Guide](https://nautobot-app-golden-config-extension-yang.readthedocs.io/en/latest/admin/install/) - How to Install, Configure, Upgrade, or Uninstall the App.
- [Developer Guide](https://nautobot-app-golden-config-extension-yang.readthedocs.io/en/latest/dev/contributing/) - Extending the App, Code Reference, Contribution Guide.
- [Release Notes / Changelog](https://nautobot-app-golden-config-extension-yang.readthedocs.io/en/latest/admin/release_notes/).
- [Frequently Asked Questions](https://nautobot-app-golden-config-extension-yang.readthedocs.io/en/latest/user/faq/).

### Contributing to the Documentation

You can find all the Markdown source for the App documentation under the [`docs`](https://github.com/jeffkala/nautobot-app-golden-config-extension-yang/tree/develop/docs) folder in this repository. For simple edits, a Markdown capable editor is sufficient: clone the repository and edit away.

If you need to view the fully-generated documentation site, you can build it with [MkDocs](https://www.mkdocs.org/). A container hosting the documentation can be started using the `invoke` commands (details in the [Development Environment Guide](https://nautobot-app-golden-config-extension-yang.readthedocs.io/en/latest/dev/dev_environment/#docker-development-environment)) on [http://localhost:8001](http://localhost:8001). Using this container, as your changes to the documentation are saved, they will be automatically rebuilt and any pages currently being viewed will be reloaded in your browser.

Any PRs with fixes or improvements are very welcome!

## Questions

For any questions or comments, please check the [FAQ](https://nautobot-app-golden-config-extension-yang.readthedocs.io/en/latest/user/faq/) first. Feel free to also swing by the [Network to Code Slack](https://networktocode.slack.com/) (channel `#nautobot`), sign up [here](http://slack.networktocode.com/) if you don't have an account.
