# SPEC — Model-Driven Compliance for Nautobot (`nautobot-app-golden-config-extension-yang`)

Status: Draft v0.9 · Owner: TBD · Last updated: 2026-12-17

**Must-haves (ADR-0011):** the operator problems reported in RFC 9968 (IAB NEMOPS workshop, May 2026) are v1 requirements, listed as MH-1 to MH-9 in section 15. A phase is not done until its must-have acceptance tests pass.

**Minimum versions:** Nautobot **3.3.0** (raised from 3.2.11 by ADR-0050) · Python **3.11**

**Naming (ADR-0010):**

| Item | Value |
|---|---|
| Repo / PyPI distribution | `nautobot-app-golden-config-extension-yang` |
| Python package / Django app label | `nautobot_golden_config_extension_yang` |
| `PLUGINS` / `PLUGINS_CONFIG` key | `nautobot_golden_config_extension_yang` |
| UI display name | Golden Config – YANG Extension |
| Companion library | `yang-adapters` (package `yang_adapters`) |
| Lab test gate | `GC_EXTENSION_YANG_LAB=1` |
| Repo | Single repo `jeffkala/nautobot-app-golden-config-extension-yang`; library in `yang-adapters/` subfolder (ADR-0012) |

**Cookiecutter inputs:** GitHub org `jeffkala` · author `Jeff Kala` · email `jeff.l.kala@gmail.com` · license `Apache-2.0` · app name/slug per the naming table · min Nautobot `3.3.0`.

**Guiding principle (ADR-0042):** make YANG accessible to an organization: robust, but never overwhelming. A Golden Config user recognizes every workflow, and a new model, page, job or setting is built only when it names a user problem GC cannot solve.

**Guiding rule (ADR-0009):** Golden Config is a hard dependency. Reuse GC for everything it already does (models, forms, jobs, hooks, Git loaders), even when the fit is not perfect; this app implements only YANG-specific parts. Generic improvements (path matching, per-rule config type, normalization hook, drift acceptance) go upstream to GC (ADR-0008), not into this app. The app depends on released GC only; draft PR nautobot/nautobot-app-golden-config#1185 is not relied on (ADR-0043).

## 1. Purpose

Make model-driven (YANG) configuration compliance and remediation practical in Nautobot by extending Golden Config (GC), without requiring users to write YANG, manage per-vendor model repositories, or tolerate noisy diffs.

The app discovers which YANG modules and protocols each software version actually supports, lets users point GC compliance rules at **YANG paths**, and compares normalized structured data (backup vs intended) on those paths, using GC's own jobs, forms and remediation.

## 2. Goals and non-goals

### Goals
- Discover, per **SoftwareVersion** (optionally per DeviceType), which management protocols answer and which YANG modules the chosen protocol advertises; store one schema per version and only the sources the rules need (ADR-0044).
- YANG rules are plain GC `ComplianceRule`s (config type JSON, custom compliance on, canonical path in `match_config`); GC `ComplianceFeature` stays the vendor-neutral concept (ADR-0043).
- Retrieve config for rule paths over gNMI, NETCONF or RESTCONF through GC's backup job, normalize to RFC 7951 JSON with libyang, and run GC compliance on it.
- Validate rendered intended JSON against the device's exact schema as part of compliance, with human-readable messages.
- Show upgrade diffs (paths added/removed/deviated between software versions).
- Remediation through GC's custom remediation, config plans and deploy job, pushed with gNMI Set / NETCONF edit-config scoped to the rule's path (ADR-0045).
- Meet every must-have in section 15 (RFC 9968 operator problems).

### Non-goals (for now)
- A general-purpose YANG IDE or full model browser for every vendor model.
- Operational-state compliance and streaming telemetry.
- A second lab platform in v1. RESTCONF is implemented in `yang-adapters` (ADR-0038) and stays: Arista EOS is the expected next platform after SR Linux.
- Mixing CLI and YANG rules on one platform (v1: a platform is either CLI or YANG; ADR-0043, future item in ADR-0047).
- Drift acceptance, module adoption, a coverage report page, and per-rule normalization options (ADR-0047).
- Fetching, compiling, or indexing modules outside the control catalog (section 6.0) in v1.
- Shipping CIS Benchmark content. The app ships a pack format and mapping tooling; users import content they are licensed to use. STIG-derived packs may be shared.

## 3. Glossary

| Term | Meaning |
|---|---|
| YANG schema | What one SoftwareVersion (optionally DeviceType) supports: the protocols that answered, the chosen protocol, its advertised modules (with features and deviations), compile status, and the verification status of each rule path. |
| Module | The source of an in-scope YANG module at a specific revision, stored once by content hash. |
| Rule path | A YANG rule's canonical path, held in GC's `ComplianceRule.match_config`. |
| Canonical path | A module-qualified schema path, e.g. `openconfig-system:system/ntp`, translated per protocol. |

## 4. Architecture

Two packages in one repo (ADR-0006, ADR-0012). The app is the repo root (template layout); `yang-adapters/` is a subfolder with its own `pyproject.toml`, installed into the app as a Poetry path dependency (`develop = true`) and publishable separately later:

```
yang-adapters (plain Python, no Django)
├── adapters/        gnmi.py, netconf.py, restconf.py
├── discovery.py     module-set retrieval, fingerprinting, source fetch
├── schema.py        libyang context build per YANG schema, path index
├── normalize.py     parse any encoding -> RFC 7951 JSON, defaults/order policy
├── paths.py         canonical path <-> XPath / gNMI path / RESTCONF URI
└── diff.py          structured diff helpers

nautobot-app-golden-config-extension-yang (Nautobot 3.x app, min 3.3.0)
├── models.py        YangSchema, YangModule, YangPath
├── jobs.py          Discover YANG Schemas (discovery + rule path verification)
├── dispatcher.py    GC custom dispatcher: get_config (structured backup), merge_config (push)
├── compliance.py    GC custom compliance (path selection, validation, normalized compare)
├── remediation.py   GC custom remediation (JSON change plan)
├── validators.py    Nautobot custom validator on GC ComplianceRule (path in schema)
├── template_content.py  YANG tab on SoftwareVersion
└── api/, ui/, filters, GraphQL
```

Dependencies: Python >= 3.11, Nautobot >= 3.3.0 (SoftwareVersion in core), `nautobot-golden-config` (released versions only), `nautobot-plugin-nornir` (inventory, credentials via Secrets Groups, threading), `libyang` (CESNET Python bindings), `pygnmi`, `ncclient`.

## 5. Data models (Nautobot app)

Two models (ADR-0044). Everything else is Golden Config's.

```
YangSchema
  software_version -> dcim.SoftwareVersion
  device_type -> dcim.DeviceType (nullable, for hardware-specific deviations)
  unique together: (software_version, device_type)
  protocols (JSON): each protocol tried at discovery and whether it answered
  protocol: gnmi | netconf | restconf — chosen for reads (gNMI, then NETCONF, then RESTCONF)
  modules (JSON): the chosen protocol's advertised inventory (name, revision, features,
    deviations; sha256 for modules with a stored source; ADR-0048)
  fingerprint — hash of the inventory and the module sources
  compile_status: pending | ok | missing_imports | error, compile_log, missing_imports
  path_status (JSON): per rule path — status (verified | empty | error), node kind,
    leaf type, detail, checked at
  discovered_at, discovered_from (Device FK, nullable)

YangModule   (every served module's source, deduplicated; app-managed storage, ADR-0003, ADR-0048)
  name, revision, namespace, organization (optional)
  sha256 — unique with name+revision; a same-revision content change is a second row
  source (text)

YangPath     (light BaseModel, no change log; replaced by each discovery; ADR-0048)
  yang_schema -> YangSchema (cascade), path (keyless canonical path, max 512)
  parent -> YangPath (cascade, null for top-level nodes); a TreeModel
  unique together: (yang_schema, path)
  kind, type, module (defining module), description
  config paths only; about 4,500 rows per SR Linux release
```

The protocol can be overridden per device in config context (`{"nautobot_golden_config_extension_yang": {"protocol": "netconf"}}`). Config paths are stored as `YangPath` rows for search, validation and upgrade impact; the compiled libyang context is still built on demand from the stored sources and cached per process for validation (ADR-0048).

## 6. Workflows

### 6.0 Control catalog scope (applies to Phases 1–2)
v1 is constrained to a **control catalog** of ~15 security controls (section 13.3).

- **Always full:** the module inventory (names, revisions, features, deviations). It is one cheap call, and fingerprints/upgrade detection need the complete list.
- **Scoped to the catalog and the rules:** source fetching, compilation, path indexing, verification, and the tree browser. A module is **in scope** if it contains a catalog control's path or a rule path, or is imported/augmented/deviated by such a module (transitive closure). Creating a rule on a path is how a module is pulled into scope (ADR-0032).
- Out-of-scope modules exist only in the schema's inventory JSON (no source, not compiled).
- A new rule path outside the stored scope is fetched and compiled by the next discovery.

### 6.1 Discovery (Phase 1)
1. One job, "Discover YANG Schemas", targets devices (filter by Platform/SoftwareVersion); one representative device per SoftwareVersion (and DeviceType when set) unless forced.
2. Check which protocols answer (capabilities or NETCONF hello only) and choose one: gNMI, then NETCONF, then RESTCONF, unless the device's config context overrides it.
3. Read the full module inventory over the chosen protocol (NETCONF: `ietf-yang-library`, fall back to `/modules-state`; gNMI: `Capabilities`). Fetch sources **for in-scope modules only** from whichever protocol serves them (on SR Linux, NETCONF `get-schema`), else from public catalogs by name/revision.
4. Build the fingerprint; skip the fetch when the version's schema has the same inventory and scope.
5. Store in-scope sources by hash; flag the same name+revision with a different hash (MH-7).
6. Compile in-scope modules with libyang (features + deviations applied). On missing imports, record them by name.
7. Verify every rule path of the platform: one config Get per path on the representative device; record verified / empty / error in the schema's path status.

### 6.2 Browsing (Phase 1)
- SoftwareVersion detail page gets a "YANG" tab: protocols that answered and the chosen one, compile status, modules in scope, rule path status, a path browser for in-scope modules, and the upgrade diff against another version.
- Lists use Nautobot's standard list views and filter drawer; the tab links to them instead of embedding search forms (ADR-0042).

### 6.3 Verification (Phase 1)
- Part of discovery (6.1 step 7); there is no separate job.

### 6.4 Rule authoring (Phase 2)
- Rules are created and edited in GC's ComplianceRule form: config type JSON, custom compliance on, canonical path in `match_config` (ADR-0043).
- A Nautobot custom validator rejects a path that is not in the platform's discovered schemas, with a readable message naming the closest paths (ADR-0046). Unverified paths are allowed and shown as such.
- The CLI-to-Path Finder links each result to GC's rule add form with the fields filled in.
- One source path per ComplianceFeature per platform is GC's own `(feature, platform)` uniqueness.
- The control pack ships as GC properties files in a Git repository, loaded by GC (ADR-0046).

### 6.5 Structured backup (Phase 2)
- GC's "Backup Configurations" job calls the platform's custom dispatcher `get_config`, which reads every rule path of the platform over the device's protocol (batched where the protocol allows), normalizes (section 8) and returns one RFC 7951 JSON document that GC stores as the device's backup (ADR-0043).
- If any rule path cannot be read, the device's backup fails with the path named; a partial document would read as compliant.

### 6.6 Intended validation (Phase 2)
- Intended JSON is produced by **GC's existing intended pipeline** (ADR-0014): GC's GraphQL SoT aggregation query supplies data, and one GC-managed Jinja template per network driver renders the device's whole JSON document, including one snippet per control. No new intent store in this app.
- Validation runs inside compliance (6.7) against the device's YANG schema with libyang; there is no separate validation job. Translate errors into human messages: "leaf `address` under `/system/ntp/servers/server[address=…]`: expected IP address".

### 6.7 Compliance (Phase 2)
- GC compliance with the custom compliance function: select the rule's canonical path at any depth from backup and intended, validate intended, and compare normalized JSON honoring list-order rules. A validation failure is a non-compliant result whose message says why.

### 6.8 Remediation (Phase 3)
- GC custom remediation returns the change plan as JSON text (operation, canonical path, data). Default operation: replace at the rule's path (ADR-0045).
- GC "Generate Config Plans" collects it into a config plan; the plan is the dry run users review.
- GC "Deploy Config Plans" refuses unapproved plans and calls the dispatcher's `merge_config`, which validates the plan and pushes it:
  - NETCONF: candidate datastore + lock + validate + confirmed-commit when supported.
  - gNMI: one Set transaction (update/replace/delete) per origin group.
- Deployments also put a Nautobot approval workflow on the deploy job.

## 7. Adapter interface (`yang-adapters`)

```python
class Adapter(Protocol):
    protocol: Literal["gnmi", "netconf", "restconf"]

    def discover(self) -> DiscoveredModules: ...
        # modules (name, revision, features, deviations), server info
    def fetch_schema(self, name: str, revision: str | None) -> str | None: ...
        # YANG source text if the device can serve it, else None
    def get_config(self, paths: list[CanonicalPath]) -> RawResponse: ...
        # config only; one round trip for all paths where possible
    def set_config(self, changes: list[Change], dry_run: bool = True) -> SetResult: ...
        # Phase 3
```

`RawResponse` carries encoding (xml, json_ietf, json) and bytes; `normalize.py` turns it into RFC 7951 JSON using the YANG schema's libyang context.

## 8. Normalization rules (most important part for user trust)
- Parse every response with libyang; output RFC 7951 JSON (module-prefixed top-level names).
- Defaults: strip schema defaults from both backup and intended (configurable per rule).
- Lists: sort by key unless `ordered-by user`.
- Config only; drop state (`config false`) nodes.
- Normalizers for device-generated values (timestamps, auto IDs) and hashed secrets (masked; compare presence, not value). These are fixed in code in v1; per-rule options are a future item (ADR-0047).
- Same normalization runs on backup and intended. Diffs on raw data are never shown as compliance results.

## 9. Golden Config integration (hard dependency; ADR-0009)

### 9.1 Reuse from GC (do not rebuild)
| Need | GC piece reused |
|---|---|
| Vendor-neutral feature | `ComplianceFeature` |
| Per-platform rule | `ComplianceRule` (config type JSON, custom compliance, path in `match_config`) |
| Compliance results, dashboards, reports | `ConfigCompliance` and GC views |
| Device scope | GC Settings (scope / dynamic groups) |
| Inventory, credentials, threading | `nautobot-plugin-nornir` (as GC uses it) |
| Path-level comparison | GC custom compliance hook |
| Remediation generation | GC custom remediation hook |
| Rule and feature loading from Git | GC properties datasource (control pack) |
| Change approval and push workflow | GC config plans and Deploy Config Plans (with the dispatcher's `merge_config`) |
| Backup/intended storage | GC's backup and intended repositories, one JSON document per device |
| Backup, intended and compliance jobs | GC's own jobs; the app adds no parallel job |

### 9.2 Implemented in this app (YANG-specific only)
Discovery (protocol detection, schema, rule path verification), in-scope module storage, gNMI/NETCONF/RESTCONF adapters, libyang normalization and validation, canonical path translation, the custom dispatcher, compliance and remediation functions, the ComplianceRule validator, the control and snippet packs, the CLI-to-Path Finder, and the Software Version YANG tab.

### 9.3 Upstream to GC (not in this app)
ADR-0008 items, starting with path matching for JSON rules, per-rule config type on one device, a pre-compare normalization hook, and drift acceptance. Until they land, the app uses existing GC hooks; detect the GC version and prefer native GC behavior when available, so workarounds can be deleted later.

### 9.4 Before writing integration code
- Read the pinned GC source to confirm: JSON backup/intended storage, custom compliance and remediation function signatures, dispatcher signatures, and config plan/deploy entry points. Record findings in an ADR.
- Known constraint: GC parses one backup per device per rule type, so CLI and JSON rules can't be mixed on one device. v1 accepts this: a platform is either CLI or YANG (Q2, ADR-0043).

## 10. Phases and acceptance criteria

### Phase 0 — Scaffolding
- Review the available NTC Nautobot skills **before** scaffolding and follow their best practices throughout (app structure, models, jobs, UI, API, testing). List the skills used in `CLAUDE.md`.
- Create `nautobot-app-golden-config-extension-yang` with the **`ntc-claude` skill** (new Nautobot app workflow), targeting Nautobot >= 3.3.0 and Python >= 3.11. The result must match the public template `nautobot/cookiecutter-nautobot-app` (`nautobot-app/`) as closely as possible (section 14.0).
- Create `yang-adapters/` inside the app repo as a plain Python package with its own `pyproject.toml` (Python >= 3.11, no Django), added to the app as a Poetry path dependency. List it as an intended difference from the template in `docs/dev/arch_decision.md`.
- Local dev stack (Nautobot + GC + nautobot-plugin-nornir) runs; CI runs unit tests.
- Containerlab add-on per section 14 (SR Linux only).
- **Reuse evaluation (section 15.3):** spike `ncdiff` (diff → edit-config / RESTCONF / gNMI Set payloads) and OpenConfig `featureprofiles` (per-feature path groups, per-vendor deviations). Record adopt/reject in an ADR before Phase 1 code that would duplicate them.
- **Done when:** `invoke tests` passes and `invoke unittest-adapters` (new task running the library's `unittest` suite in the dev container) passes; `invoke lab-up` brings up the SR Linux lab and seeds Nautobot with its devices in one command; `invoke build-and-check-docs` passes; and a diff against a fresh cookiecutter bake shows only intended, documented differences (14.0).

### Phase 1 — Discovery and verification (read-only)
- **Done when:**
  - Discovery records which protocols answer for a lab device, chooses one, and creates one YANG schema for its software version.
  - Re-running discovery on an identical device changes nothing.
  - Missing imports are reported by module name.
  - SoftwareVersion "YANG" tab shows protocols, modules in scope, rule path status, and the path tree.
  - Discovery marks each rule path verified/empty/error.
  - **Upgrade impact report (MH-7, moved from Phase 4):** given the YANG schemas of two software versions of the same platform, list catalog paths added, removed, type-changed, or newly deviated, and flag rules and intended data that would break on the target version. Tested with two pinned SR Linux tags in the lab.
  - **Pre-flight check (MH-7):** validate a device's intended data against a *target* software version's YANG schema before an upgrade.
  - **Protocol auto-selection (MH-8):** discovery records which protocols work per SoftwareVersion and chooses one automatically; users can override per device in config context but never have to choose.

### Phase 1.5 — Benchmark packs and control mapping
Goal: turn benchmark recommendations into ComplianceFeatures and per-platform YANG paths, shipped as a GC properties pack.

1. **Import** a benchmark source (catalog-author tooling, not an app job; ADR-0047): DISA STIG XCCDF (parse directly) or a user-supplied CIS export/PDF extraction (user's license). Each rule becomes: id, title, severity, CLI audit check, CLI remediation.
2. **Classify** each rule: `config` (automatable), `state` (operational, deferred), `manual` (policy, not automatable).
3. **Map CLI to path on a lab device** (`yang-adapters` mapping tool): snapshot get-config over NETCONF/gNMI, apply the remediation CLI, snapshot again, diff. Changed nodes = native path. Also record whether an OpenConfig path changed.
4. **Review:** a person confirms each mapping (LLM-proposed mappings allowed as suggestions; the lab diff is the proof).
5. **Emit a pack:** GC properties files (compliance features and JSON rules with the canonical path in `match_config`) plus a Jinja snippet per control, generated from the reviewed catalog (ADR-0046).
6. **Document coverage:** the catalog and docs list, per platform, controls mapped to OpenConfig / native-only / no YANG path (CLI needed) / not automatable. There is no coverage page.

- **Done when:**
  - Every catalog control that applies to SR Linux is mapped with reviewed paths; the rest are marked N/A in the catalog (ADR-0013).
  - A Git repository holding the pack, added to Nautobot as GC properties, creates the ComplianceFeatures and ComplianceRules through GC's own sync.
  - The docs list CLI-only and N/A controls per platform (MH-3, MH-5).
  - **CLI-to-path finder (MH-4):** a UI where a user enters a CLI line (or keyword) for a platform and gets matching native and OpenConfig paths, ranked, with verification status. Backed by reviewed mappings plus schema search; works without a lab device for already-mapped lines.

### Phase 2 — Structured backup, intended validation, compliance
- **Done when:**
  - A YANG ComplianceRule for NTP on SR Linux produces compliant/non-compliant results correctly, tested once with a native path and once with the OpenConfig path (switching the rule's path) to prove both model families work.
  - Changing only default values or list order does not create a non-compliant result.
  - Invalid intended data fails validation with a human-readable message.
  - Every YANG-mappable catalog control that applies to SR Linux runs with zero false positives after normalization.
  - Backup, intended and compliance run through GC's own jobs with released GC; YANG results show in GC's compliance views like any other rule.
  - A rule whose path is not in the platform's schema is refused by GC's rule form with a readable message.

### Phase 3 — Remediation
- **Done when:** GC config plans show the change plan for non-compliant YANG rules; Deploy Config Plans pushes only approved plans, using confirmed-commit (NETCONF) or one Set (gNMI); a failed push leaves the device unchanged.

### Phase 4 — RESTCONF adapter, path suggestions

### Phase 5 — Simplify around Golden Config (ADR-0042 to ADR-0047)
Rework of Phases 1–4 after the first UAT review. The app is unreleased, so initial migrations are rewritten.

- **Done when:**
  - The app's models are `YangSchema` and `YangModule` (and `YangPath`, added by ADR-0048); SchemaSet, SchemaBinding, SchemaMember, ModuleAdoption, TrackedPath, YangPlatformSetting, YangRuleExtension and DriftAcceptance are gone.
  - The app's only job is "Discover YANG Schemas"; verification, validation, pack import and remediation run as described in sections 6.1, 6.7, 6.4 and 6.8.
  - YANG rules are JSON rules with released GC; nothing depends on GC #1185.
  - The drift report, coverage report and Create YANG Rule pages are gone; the CLI-to-Path Finder links to GC's rule form.
  - App navigation is one "YANG" group under Golden Config; list views use Nautobot's standard filter drawer.
  - `invoke lab-up` gives a working demo with fewer UI steps than v0.8 needed (44), and the getting-started guide is rewritten for the new flow.
  - A path missing from a release no longer fails the device's backup: the backup leaves it out with a warning, and the rule's compliance result says the release does not have it, instead of asking for another discovery.
  - All must-haves in section 15 pass with the revised acceptance.

## 11. Testing strategy
- **Framework: `unittest`, not pytest.** The app uses Django/Nautobot test classes (`nautobot.core.testing` / `django.test.TestCase`, including Nautobot's API, view, filter-set, and model test helpers) run by `nautobot-server test` through the template's `invoke unittest` / `invoke tests`. Django setup (DB, migrations, app config) works better this way. Do not add pytest or pytest-django to the app.
- `yang-adapters` also uses stdlib `unittest` (`python -m unittest`) for one consistent style across both packages.
- Unit tests with recorded device responses (fixtures per vendor/protocol) for discovery and normalization.
- Golden tests for normalization: same config in XML and JSON_IETF must normalize to identical JSON.
- Integration tests run against the SR Linux containerlab topology from section 14 (app: Django tests in `tests/integration/`, gated by `GC_EXTENSION_YANG_LAB=1`; library: `unittest` tests in `tests/integration/` gated by the same variable with `@unittest.skipUnless`). Run locally with `invoke integration-tests`; run in CI as a separate job (Linux runner with Docker) on PRs to main.
- Never push config to non-lab devices from tests.

## 12. Open questions
- **Q1 (resolved, ADR-0043):** normalized backups are one RFC 7951 JSON document per device in GC's backup repository, produced by the custom dispatcher's `get_config`.
- **Q2 (resolved, ADR-0043):** in v1 a platform is either CLI or YANG. Mixing them on one device needs GC per-rule config types (ADR-0008 item 2) and is a future item (ADR-0047). The draft GC PR #1185 is not relied on.
- **Q3:** Representative-device discovery vs per-device discovery cadence.
- **Q4 (resolved, ADR-0044):** only in-scope module sources are stored, as DB text, deduplicated by hash.
- **Q5 (resolved, ADR-0034):** the finder ranks by relevance, then verified, then OpenConfig.
- **Q6 (resolved, ADR-0047):** the STIG XCCDF import job is removed from the app; a benchmark import for catalog authors is a future item.

## 13. Pre-build decisions (settle before Claude Code starts Phase 0)

### 13.1 Version pins
- Python: **>= 3.11** · Nautobot: **>= 3.3.0** · Golden Config: `TBD` (minimum release supporting Nautobot 3.3.0) · nautobot-plugin-nornir: `TBD` (same). Claude Code reads the GC source at the pinned version.

### 13.2 Lab platforms
- Platform A (required, used in CI): Nokia SR Linux — image is freely pullable from `ghcr.io/nokia/srlinux`; gNMI-first, OpenConfig available. See section 14.
- **v1 is SR Linux only (ADR-0013).** A second platform (e.g. Cisco Cat8kv or XRd) is deferred until a freely available image or a sponsor lab exists. Nothing in v1 may require licensed images.

### 13.3 Initial control catalog (candidate; confirm during Phase 1.5)
| # | Control | Likely source |
|---|---|---|
| 1 | SSH server enabled, version 2 only | OC system/ssh-server or native |
| 2 | SSH timeout and authentication retries | native likely |
| 3 | Telnet disabled on management lines | native |
| 4 | AAA enabled for login | OC system/aaa or native |
| 5 | TACACS+ servers configured | OC system/aaa/server-groups |
| 6 | Local credentials use strong hashed secrets | native; presence-only compare |
| 7 | Login banner configured | OC system/config/login-banner |
| 8 | NTP servers configured | OC system/ntp |
| 9 | NTP authentication enabled | OC system/ntp or native |
| 10 | Remote syslog servers configured | OC system/logging |
| 11 | Logging timestamps / buffered logging | native likely |
| 12 | SNMPv3 only; no v1/v2c communities | native mostly |
| 13 | HTTP/HTTPS management server disabled or restricted | native |
| 14 | Session exec-timeout on lines | native |
| 15 | Legacy services disabled (e.g. IP source-route) | native |

"Likely source" is a hypothesis; the lab mapping is authoritative. Controls are defined vendor-neutrally; for v1 they are mapped on SR Linux, and controls with no SR Linux equivalent (likely #3, #14, #15) are recorded as N/A, not failures. The benchmark importer is tested with a STIG XCCDF fixture even though the mapping runs on SR Linux.

### 13.4 Intent data
- **Decided (ADR-0014):** GC's existing intended pipeline — GraphQL SoT aggregation query + Jinja templates rendering JSON per YANG rule. The benchmark pack ships a sample template and expected JSON per applicable control.

### 13.5 Success measure for v1
- All catalog controls that apply to SR Linux enforced via YANG; zero false positives after normalization; N/A and CLI-only controls listed in the docs.

## 14. Development environment and lab add-on

### 14.0 Alignment with the public cookiecutter (source of truth for layout)
Reference: `https://github.com/nautobot/cookiecutter-nautobot-app/tree/main/nautobot-app`. If the `ntc-claude` skill's output and the template disagree, **the template wins** unless an ADR says otherwise.

- **Verify:** bake the template with the same inputs (app name, slug, min Nautobot version) and diff against the generated repo. Every difference is either removed or listed in `docs/dev/arch_decision.md`.
- **Repo root:** keep the template's files: `.github/`, `changes/`, `development/`, `docs/`, `mkdocs.yml`, `pyproject.toml`, `tasks.py`, `invoke.example.yml`, `invoke.mysql.yml`, `.readthedocs.yaml`, `.yamllint.yml`, `.dockerignore`, `README.md`, `LICENSE`.
- **pyproject:** keep the template's Poetry layout, dev dependencies, and tool config (ruff, pylint + pylint-nautobot, towncrier, coverage); only narrow `python` to `>=3.11` and set the Nautobot lower bound to `3.3.0`.
- **Invoke tasks:** keep every template task and name unchanged (`build`, `start`, `stop`, `destroy`, `debug`, `cli`, `nbshell`, `makemigrations`, `migrate`, `docs`, `build-and-check-docs`, `generate-release-notes`, `ruff`, `pylint`, `autoformat`, `yamllint`, `markdownlint`, `djlint`, `check-migrations`, `unittest`, `unittest-coverage`, `tests`, `generate-app-config-schema`, `validate-app-config`, and the rest). Add lab tasks (14.2) to the same `tasks.py` collection using the template's patterns (context config, `docker_compose` helper, `is_truthy`). `invoke tests` stays the template's aggregate; lab tests are separate.
- **Docker Compose:** keep `development/docker-compose.{base,redis,postgres,mysql,dev,ephemeral-ports}.yml`, `Dockerfile`, `nautobot_config.py`, env files. The lab file `development/docker-compose.clab.yml` is opt-in through the `compose_files` list in `invoke.yml`, the same way the template does MySQL. Default `compose_files` is unchanged.
- **Docs (mkdocs, template nav):**
  - `docs/user/` — overview, getting started, use cases, FAQ, external interactions (gNMI/NETCONF devices, public YANG catalogs).
  - `docs/models/` — one page per app model.
  - `docs/admin/` — install, upgrade, uninstall, compatibility matrix (Nautobot 3.3.0+, Python 3.11+, GC and nornir app minimums), release notes.
  - `docs/dev/` — extending, contributing, `dev_environment.md` (document the lab add-on here), release checklist, code reference, **`arch_decision.md` holding the ADRs** from this project, and `prior_art.md` (research behind section 15; add it to the Developer Guide nav).
- **Release notes:** towncrier fragments in `changes/` per the template; every PR adds a fragment.
- **CI:** keep the template's `.github/workflows/` (ci, coverage, upstream_testing, prepare_release, release). Add the lab integration job as a separate workflow file instead of heavily modifying `ci.yml`.
- **`yang-adapters/`:** lives in the app repo (ADR-0012) with its own `pyproject.toml`; reuse the app's ruff/pylint config; its tests run via the new `invoke unittest-adapters` task. It is the only top-level addition to the template layout besides `lab/` and the compose add-on.

### 14.1 Scaffolding and skills
- The Nautobot app is created with the `ntc-claude` skill. NTC Nautobot skills are consulted up front and followed for best practices; deviations need an ADR.
- Keep the generated (template-aligned) invoke tasks and Docker Compose layout; the lab is an **add-on**, not a replacement.

### 14.2 Containerlab add-on (SR Linux only)
- **Image:** `ghcr.io/nokia/srlinux` at a pinned tag (set in `lab/.env`; no login required). Also pin a `SRL_TAG_PREVIOUS` (an older release) so the upgrade impact report (MH-7) can be tested by deploying one node per tag.
- **Topology:** `lab/topology.clab.yml` — two SR Linux nodes (`srl1`, `srl2`) with one link between them. Keep it this small.
- **Startup configs:** `lab/configs/srl1.cfg`, `srl2.cfg` enable gNMI and, if the pinned SR Linux version supports it, the NETCONF server; set the management credentials used by Nautobot Secrets; enable the OpenConfig management mode needed for OpenConfig paths.
- **Compose:** `development/docker-compose.clab.yml` runs containerlab itself as a container (privileged, host network/PID as containerlab requires, Docker socket mounted) so users don't install containerlab on the host. Opt-in via `compose_files` in `invoke.yml` (14.0); the lab tasks may also add it for their own run.
- **Invoke tasks:**
  - `invoke lab-up` — deploy topology, wait for gNMI (and NETCONF if enabled) to answer, then run a seed job that creates the lab Location, Platform, SoftwareVersion, Devices, management IPs, and Secrets Group in Nautobot.
  - `invoke lab-down` — destroy the topology and remove seeded objects (optional flag to keep them).
  - `invoke lab-status` — show nodes, management IPs, and protocol reachability.
  - `invoke integration-tests` — `lab-up` if not running, then run lab tests for the app and `yang-adapters/`, then `lab-down` unless `--keep-lab`:
    - App: Django `unittest` via `nautobot-server test`. Lab tests live in `nautobot_golden_config_extension_yang/tests/integration/`, skip unless `GC_EXTENSION_YANG_LAB=1`, and run via the template's `unittest` task with `--label` pointing at that module. Don't change the template's `unittest`/`tests` tasks.
    - `yang-adapters`: `GC_EXTENSION_YANG_LAB=1 python -m unittest discover -s tests/integration`.
- **Platform note:** containerlab needs a Linux Docker host. Document macOS/Windows use via a Linux VM or remote Docker host.

### 14.3 Integration tests using the lab
- Phase 1: discovery records the protocols that answer and creates one YANG schema per version; rerun creates no duplicate; rule paths are marked verified/empty/error.
- Phase 1.5: CLI-to-path mapping produces stable mappings for the SR Linux controls.
- Phase 2: change a control on `srl1` out-of-band and confirm a non-compliant result; revert and confirm compliant; change only defaults/list order and confirm no false positive.
- Phase 3: remediation on `srl2` only, through an approved GC config plan, with confirm/rollback tested.
- MH-7: deploy `srl1` on `SRL_TAG_PREVIOUS` and `srl2` on the current tag; the upgrade impact report lists the catalog path differences between them.

## 15. Must-haves from operator research (ADR-0011)

Source: RFC 9968, "Report from the IAB Workshop on the Next Era of Network Management Operations (NEMOPS)", May 2026, plus prior art in `docs/dev/prior_art.md`. Each must-have names the operator problem, the requirement, the phase, and how it is accepted.

### 15.1 Must-haves

| ID | Operator problem (RFC 9968) | Requirement | Phase | Acceptance |
|---|---|---|---|---|
| MH-1 | Tools must be easy to use and "just work"; lack of open-source tools blocks adoption | Install is `pip install` + add to `PLUGINS`. `invoke lab-up` gives a working demo. Getting-started doc takes a new user from install to a first YANG compliance result on the lab. The 15-control catalog ships as a ready pack. | 0–2 | A new user follows `docs/user/app_getting_started.md` on the lab and sees compliance results without writing code or YANG. |
| MH-2 | Network engineers are usually not developers; in-house tools take years | No-code main path: every common workflow (discover, find a path, create rule, run compliance, remediate) works from the UI or a YAML pack, using GC's own forms and jobs wherever they exist. Python hooks are optional for advanced use. All validation errors are human-readable (section 6.6). | 1–2 | Each workflow has a UI path and a test; no workflow requires Python. |
| MH-3 | NETCONF/YANG coverage is incomplete; CLI scraping is still necessary | CLI and YANG compliance report together in GC's views; in v1 each platform is either CLI or YANG (Q2, ADR-0043), and mixing on one device is a future item. The docs list which controls need CLI per platform. | 1.5–2 | YANG and CLI results show in the same GC compliance views; the docs list CLI-only controls for SR Linux. |
| MH-4 | Engineers who know CLI can't find the matching YANG leaves | CLI-to-path finder UI (Phase 1.5) plus path search in the tree browser by CLI keyword, showing native and OpenConfig results side by side. | 1.5 | For each catalog control that applies to SR Linux, entering the CLI line returns the reviewed path(s). |
| MH-5 | Vendor YANG diverges from CLI; vendor-specific knobs don't map to standard models; deviations are a partial fix | Native models are first-class (no OpenConfig-only assumption). Deviations are applied when compiling. The docs list CLI-only knobs. | 1–1.5 | A control is enforceable via a native path where OpenConfig lacks it. |
| MH-6 | OpenConfig models lack feature richness and stability for some operators | No OpenConfig preference by default; discovery marks each rule path verified / empty / error per version; rules can only target paths in the discovered schema (ADR-0046). | 1 | Verification status shown per path on the YANG tab and in the finder; GC's rule form refuses a path outside the schema. |
| MH-7 | Model and API changes between releases break automation; YANG falls short for operational stability and validation | Upgrade impact report and pre-flight validation against a target version (Phase 1). Same-revision content changes are flagged (sha256). | 1 | Two-tag SR Linux lab test (14.3). |
| MH-8 | Debate fatigue over which protocol and model to use | Protocol chosen automatically per version from discovery; one canonical path per rule translated per protocol; users never have to pick a protocol to get started. | 1 | Discovery chooses the version's protocol; a rule works without the user selecting one; a config context override changes it per device. |
| MH-9 | RFC recommends off-box translation adapters, open-source reference implementations, interop testing, and client libraries | `yang-adapters` is a standalone open-source library with no Nautobot dependency; the SR Linux lab is a public, reproducible reference; normalization golden tests double as interop tests. | 0–2 | Library usable and tested outside Nautobot. |

### 15.2 Should-haves

| ID | Source | Requirement | Phase |
|---|---|---|---|
| SH-1 | Nokia EDA lets operators accept or reject detected deviations | Removed from this app (ADR-0047): drift acceptance is generic and is proposed to GC instead (ADR-0008 item 7). | — |
| SH-2 | OpenConfig featureprofiles groups paths per feature with per-vendor deviation flags | Use featureprofiles path groups to seed catalog paths and expected vendor gaps, if the Phase 0 spike adopts it. | 1.5 |

### 15.3 Reuse before building
- **ncdiff (Cisco, Apache-2.0):** can express a config diff as a NETCONF edit-config, RESTCONF requests, or a gNMI SetRequest. Evaluate for Phase 3 remediation payloads and for diff presentation.
- **OpenConfig featureprofiles:** per-feature OpenConfig path groups and vendor deviation flags; evaluate as catalog seed data (SH-2).
- **Lesson from Cisco YDK (archived):** generated per-model SDKs died when maintenance stopped. Keep to runtime schema loading (ADR-0002), few dependencies, and template-standard docs.

### 15.4 Positioning
- Commercial tools (Cisco NSO, Nokia EDA) prove model-driven compliance works but are paid and vendor-centred.
- NetBox Labs' gNMI discovery can capture a device's full config as OpenConfig JSON, but it does discovery, not compliance or remediation.
- This app's gap to fill: open-source, multi-vendor, model-driven compliance inside the source of truth, reusing Golden Config, with native and OpenConfig treated equally.

## 16. Execution rules for Claude Code

- **One phase per session.** Finish the phase, open one PR against `develop`, report each acceptance criterion and must-have as pass/fail with evidence, then stop and wait for review. Do not start the next phase unprompted.
- **Version pins:** at Phase 0, pick the newest Golden Config and nautobot-plugin-nornir releases that support Nautobot 3.3.0, the latest stable SR Linux tag, and one older major SR Linux tag (`SRL_TAG_PREVIOUS`). Record all pins and the reason in an ADR.
- **SR Linux NETCONF:** check whether the pinned tags support a NETCONF server. If not, NETCONF tests are skipped with a clear reason and gNMI covers the lab; record this in the ADR.
- **libyang:** confirm whether the Python `libyang` package bundles the C library; if not, install it in the template's `development/Dockerfile`. Confirm the dev image builds in Phase 0.
- **Seed data:** Platform `network_driver` is `nokia_srl` (netutils); lab credentials come from a Nautobot Secrets Group backed by environment variables (`development/creds.env`, following the template's `creds.example.env` pattern).
- **Git:** NTC branch model (`develop` for work, `main` for releases); one PR per phase; towncrier fragment types from the template.
- **When blocked:** if a decision is missing or the spec conflicts with what the code or upstream projects actually do, stop, write the question and options in the PR description, and pick no default for anything irreversible.

