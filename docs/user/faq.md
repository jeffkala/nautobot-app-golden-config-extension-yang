# Frequently Asked Questions

## Do I need to know YANG to use this app?

No. Modules are discovered from devices, paths are picked from adopted modules, and validation errors are written in plain language. Writing YANG is never required.

## Does this replace Golden Config?

No. Golden Config is required. This app adds YANG-specific discovery, normalization and validation; compliance results, reports and settings remain Golden Config's.

## Which platforms are supported?

Development and testing target Nokia SR Linux, whose images are freely available. The design is vendor-neutral (gNMI, NETCONF, native and OpenConfig models).
