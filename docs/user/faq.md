# Frequently Asked Questions

## Do I need to know YANG to use this app?

No. Modules are discovered from devices, rules come from the control pack or the CLI-to-Path Finder, and validation errors are written in plain language. Writing YANG is never required.

## Does this replace Golden Config?

No. Golden Config is required. Its jobs, compliance results, config plans and settings are used as they are; this app adds discovery, normalization and validation for YANG platforms.

## Can a device have both CLI and YANG rules?

Not in v1. Golden Config keeps one backup per device, so a platform is either CLI or YANG.

## Which platforms are supported?

Nokia SR Linux, whose images are freely available. The design is vendor-neutral (gNMI, NETCONF, RESTCONF, native and OpenConfig models); Arista EOS is the expected next platform.
