# YANG Platform Setting

The protocol the app uses for a platform's YANG rules.

Discovery sets `default_protocol` from what the devices support, preferring gNMI, then NETCONF, then RESTCONF. If you change it yourself, set `overridden`; discovery then leaves the setting alone.

- `platform` (Platform): The platform, one setting per platform.
- `default_protocol` (choice): `gnmi`, `netconf` or `restconf`.
- `overridden` (boolean): Set by a user; discovery no longer changes it.
