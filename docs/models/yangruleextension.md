# YANG Rule Extension

Adds YANG settings to a Golden Config compliance rule. The rule must have config type YANG and **Custom Compliance** turned on, so Golden Config calls this app's normalized comparison for it. **Create YANG Rule** and the control pack import set both for you.

- `compliance_rule` (Compliance Rule): The Golden Config rule, one extension per rule.
- `canonical_path` (string): The YANG path, in `module:node/child[key=value]` form.
- `protocol` (choice, optional): Protocol used to read the path. Empty uses the [platform's default protocol](yangplatformsetting.md).
- `gnmi_origin` (string, optional): gNMI origin. Empty derives it from the path's module.
- `ignore_paths` (list): Relative paths excluded from comparison.
- `normalize_options` (JSON): Normalization options for the comparison.
