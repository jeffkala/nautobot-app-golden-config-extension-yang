# Architecture Decision Records

Decisions that shape this app and the `yang-adapters` library. Format: Context · Decision · Consequences. Status values: Proposed, Accepted, Superseded by ADR-XXXX, or Accepted and superseded in part by ADR-XXXX (naming the part). To change direction, add a new ADR that supersedes the old one.

---

## ADR-0001: Anchor schemas on SoftwareVersion + protocol
**Status:** Accepted; superseded in part by ADR-0044 (one schema per software version; the protocol is detected, not part of the key)

**Context:** The supported YANG schema is driven mainly by OS version, not hardware. One DeviceType can run many versions; one image runs on many DeviceTypes. Devices can also expose different models over gNMI vs NETCONF.

**Decision:** SchemaSets bind to `SoftwareVersion` (Nautobot core) + protocol, with an optional `DeviceType` qualifier for hardware-specific deviations.

**Consequences:** Discovery can run once per version+protocol on a representative device. Requires SoftwareVersion data to be populated and accurate on devices.

---

## ADR-0002: libyang is the schema and normalization engine
**Status:** Accepted

**Context:** We need runtime loading of discovered schemas, correct handling of features/deviations/augments, parsing of XML and JSON, and validation. Pydantify generates Pydantic code from YANG and serializes RESTCONF payloads, but is alpha, requires code generation per schema, and does not parse XML.

**Decision:** Use libyang (CESNET Python bindings) for compile, parse, validate, normalize, and diff. Pydantify may be used optionally as a developer aid for writing intended-data renderers for adopted paths.

**Consequences:** Native library dependency (libyang) in the container image. No generated code per SchemaSet.

---

## ADR-0003: App-managed module storage, not user-registered Git repos
**Status:** Accepted

**Context:** Requiring users to register a Git repository per vendor is unwieldy in multi-vendor environments. Discovered modules are machine-collected and immutable per hash.

**Decision:** The app stores module sources itself, deduplicated by sha256. Optionally it mirrors them to an app-owned Git repo for history/export. Missing sources are fetched from public catalogs (OpenConfig public, YangModels/yang).

**Consequences:** Users never manage model repos. Storage backend choice (DB text vs FileProxy vs object storage) is open question Q4.

---

## ADR-0004: Extend GC ComplianceRule; don't add a parallel binding object
**Status:** Superseded by ADR-0043

**Context:** Golden Config already models the vendor-neutral idea (ComplianceFeature) and per-platform nuance (ComplianceRule).

**Decision:** Add `YangRuleExtension`, one-to-one with `ComplianceRule`, holding canonical path, protocol, gNMI origin, ignore paths, and normalization options. Enforce one source path per feature per platform.

**Consequences:** No GC fork. UI must surface the extension on the ComplianceRule pages (template extensions). Depends on GC's custom compliance hook for path-level comparison.

---

## ADR-0005: Protocol order — gNMI and NETCONF first, RESTCONF later
**Status:** Accepted

**Context:** NETCONF has the best discovery (yang-library + get-schema), transactions (candidate, lock, confirmed-commit), and broad config support; its XML complexity is absorbed by libyang. gNMI is forward-looking for OpenConfig-first platforms and aligns with telemetry, but Set support varies by vendor/version and it cannot serve schema source. RESTCONF adds the least beyond NETCONF and has the thinnest vendor coverage.

**Decision:** Build gNMI and NETCONF adapters in Phase 1; RESTCONF in Phase 4 if a platform needs it. Platform has a default protocol; a rule can override.

**Consequences:** gNMI discovery depends on public catalog resolution for sources.

---

## ADR-0006: Two packages; reuse nautobot-plugin-nornir
**Status:** Accepted (amended by ADR-0012: both packages live in one repo)

**Context:** Transport/normalization logic should be testable without Django and reusable outside Nautobot. Nautobot already has inventory, credentials, threading, and dispatcher mapping via nautobot-plugin-nornir, which GC uses.

**Decision:** `yang-adapters` (plain Python) + `nautobot-app-golden-config-extension-yang` (Nautobot app). The app exposes adapters as Nornir tasks and a custom dispatcher via nautobot-plugin-nornir. Structured backup may use its own job if GC's CLI-oriented dispatcher interface doesn't fit.

**Consequences:** Two packages (in one repo per ADR-0012). Adapter interface must stay stable.

---

## ADR-0007: Scope discovery work to a control catalog
**Status:** Accepted

**Context:** Fetching and compiling every vendor module is where most YANG failures happen (missing imports, broken modules, huge trees), and most of it is irrelevant to the controls being enforced.

**Decision:** Always record the full module inventory (cheap; needed for fingerprints and upgrade detection). Limit source fetch, compilation, adoption, path indexing, probes, and browsing to modules that contain a catalog control's path plus their transitive imports/augments/deviations. v1 catalog = ~15 security controls (SPEC 13.3), derived via benchmark packs (SPEC Phase 1.5).

**Consequences:** Much smaller failure surface and faster discovery. Adding controls triggers scoped fetch/compile on existing SchemaSets. Users can pull a module into scope manually.

---

## ADR-0008: Proposed upstream changes to Golden Config for path-based compliance
**Status:** Proposed (upstream discussion with GC maintainers)

**Context:** GC's lifecycle is whole-device files: one backup, one intended, split by rule at compare time. JSON rules match top-level keys only; XML rules accept XPath. CLI and JSON rules can't be mixed on one device. YANG works best per subtree (`module:container`). Today this app must work around GC through custom compliance, custom dispatchers, and a one-to-one extension model.

**Decision:** Propose these small, backward-compatible GC changes:

1. **Path matching for JSON rules** — `config_to_match` accepts a path at any depth (like XML's XPath), not only top-level keys.
2. **Per-rule config type on one device** — dispatch compliance per rule, so CLI, JSON, and XML rules can coexist on a device.
3. **Per-rule data storage** — backup and intended can be stored per rule (fragment), alongside today's whole-file mode.
4. **Pluggable data providers per rule** — a rule can name a backup provider and an intended provider (e.g. structured get, structured renderer), not only the CLI-oriented `get_config` dispatcher.
5. **Pre-compare normalization hook** — a per-rule hook applied to both backup and intended before diff, separate from custom compliance.
6. **Structured remediation output** — remediation can return operations (`op`, `path`, `data`), not only config text.
7. **Drift acceptance** — accept a non-compliant result as a documented exception (who, why, expiry) and report accepted drift apart from unaccepted drift (SPEC SH-1, removed from this app by ADR-0047).

Draft PR nautobot/nautobot-app-golden-config#1185 explored items 1–3 as a `yang` rule type; it is not expected to be accepted, and this app does not depend on it (ADR-0043).

**Consequences:** If accepted, this app shrinks to discovery, adapters, normalization, and intent layout, with GC owning the per-rule lifecycle. If not, the app keeps implementing items 1–6 through existing GC hooks. Items 1, 2, and 5 have the most value and are the least invasive; propose them first. Each item should describe "path" generically (a YANG path or a CLI parent-line chain), so CLI users benefit too.

---

## ADR-0009: Golden Config is a hard dependency; YANG-specific work only in this app
**Status:** Accepted (final)

**Context:** Options considered: depend on GC, fully standalone, or standalone with an optional GC bridge. The project maintainer also maintains GC and has a draft GC PR covering some generic path-based features.

**Decision:** `nautobot-app-golden-config-extension-yang` requires GC. Reuse GC's ComplianceFeature, ComplianceRule, ConfigCompliance, settings/scope, Nornir integration, custom compliance and remediation hooks, and config plans/deploy wherever they fit (SPEC 9.1). Implement only YANG-specific parts in this app (SPEC 9.2). Generic capabilities go upstream to GC via small, backward-compatible PRs (ADR-0008); the test is "would a CLI-only GC user benefit?".

**Consequences:** No parallel compliance models or UI; YANG results appear natively in GC. The app's release cadence is tied to supported GC versions, so pin a minimum GC version and detect newer GC features to retire workarounds. Reaffirms ADR-0004 (one-to-one `YangRuleExtension`).

---

## ADR-0010: App name makes the Golden Config dependency explicit
**Status:** Accepted (final)

**Context:** GC is a hard dependency (ADR-0009). The name should make that obvious in PyPI, the Nautobot app list, and docs. "gc" alone is ambiguous.

**Decision:** Repo/distribution `nautobot-app-golden-config-extension-yang`; Python package and app config key `nautobot_golden_config_extension_yang`; UI display name "Golden Config – YANG Extension". The companion library stays `yang-adapters` because it deliberately has no Nautobot dependency.

**Consequences:** Long package name, accepted for clarity. Use the same prefix pattern for any future GC extensions (e.g. `nautobot-app-golden-config-extension-<topic>`).

---

## ADR-0011: RFC 9968 operator problems are v1 must-haves
**Status:** Accepted (final)

**Context:** Model-driven tools have repeatedly failed adoption for the same reasons. RFC 9968 (IAB NEMOPS workshop report, May 2026) records them from operators directly: tools that don't "just work", engineers who aren't developers, incomplete YANG coverage forcing CLI, difficulty mapping CLI to YANG leaves, vendor divergence, OpenConfig maturity gaps, breakage across releases, and protocol/model debate fatigue. Prior art (Cisco NSO, Nokia EDA, ncdiff, yang-json-validator, featureprofiles, archived Cisco YDK) shows the same issues and some reusable pieces.

**Decision:** Treat each reported problem as a must-have with a named requirement, phase, and acceptance test (SPEC 15.1, MH-1 to MH-9). Consequences for the plan: upgrade impact report and pre-flight validation move to Phase 1; CLI-to-path finder becomes a user-facing Phase 1.5 feature; CLI and YANG rules on one device become required (Q2 resolved); the no-code path is the primary path; native and OpenConfig models are treated equally. Drift acceptance and featureprofiles seeding are should-haves (SPEC 15.2). Evaluate ncdiff and featureprofiles for reuse in Phase 0.

**Consequences:** More Phase 1 scope, but it targets the most cited reasons tools get abandoned. MH-3 depends on the upstream GC change (ADR-0008 item 2) or a temporary in-app fallback.

---

## ADR-0012: One repo; yang-adapters as a subfolder package
**Status:** Accepted (final)

**Context:** The app repo must match the cookiecutter template root. Two separate repos would keep the template pristine but add release and CI overhead early on.

**Decision:** Single repo `jeffkala/nautobot-app-golden-config-extension-yang`. The root is the app in template layout. `yang-adapters/` is a subfolder package with its own `pyproject.toml`, no Django imports, installed into the app as a Poetry path dependency, and tested by a new `invoke unittest-adapters` task. It is documented as an intended difference from the template.

**Consequences:** One PR flow and one CI. The library can still be split out or published separately later because it keeps its own packaging and has no Nautobot dependency. Amends ADR-0006.

---

## ADR-0013: v1 lab and acceptance scope is SR Linux only
**Status:** Accepted (final). Discovery is widened to every standard module inventory by ADR-0051.

**Context:** Only SR Linux images are freely pullable. Cisco images need licenses, and several catalog controls (Telnet, exec-timeout, IP source-route) have no SR Linux equivalent.

**Decision:** v1 development, CI, and acceptance use SR Linux only. Controls without an SR Linux equivalent are N/A in the coverage report, not failures. Native and OpenConfig paths are both exercised on SR Linux. A second platform is deferred.

**Consequences:** Multi-vendor claims in v1 rest on design (canonical paths, adapters), not on a second lab platform. The benchmark importer is tested with a STIG XCCDF fixture.

---

## ADR-0014: Intended data comes from GC's existing pipeline
**Status:** Accepted (final)

**Context:** Phase 2 needs intended JSON per YANG path. Options were GC's GraphQL + Jinja pipeline, config contexts, or a new intent model.

**Decision:** Reuse GC's intended pipeline: the GraphQL SoT aggregation query supplies data, and Jinja templates render JSON for each YANG rule's path. Benchmark packs ship sample templates and expected JSON per control.

**Consequences:** No new intent store; consistent with ADR-0009. Layered per-subtree intent files are not part of v1.


---

## ADR-0015: Version pins for v1 development
**Status:** Accepted. The Nautobot pin is superseded by ADR-0050.

**Context:** SPEC 13.1 and 16 ask for the newest Golden Config and nautobot-plugin-nornir releases that support Nautobot 3.2.11, the latest stable SR Linux tag, and one older SR Linux release. Checked on PyPI and ghcr.io on 2026-12-16.

**Decision:**

| Component | Pin | Reason |
|---|---|---|
| Python | `>=3.11,<3.15` (dev image 3.12) | SPEC minimum; upper bound follows Nautobot. |
| Nautobot | `>=3.2.11,<4.0.0` | SPEC minimum (3.3.0 is the newest release). |
| `nautobot-golden-config` | `>=3.1.0,<4.0.0` | 3.1.0 is the newest release; requires `nautobot>=3.1.0` and `nautobot-plugin-nornir>=3.4.0`. |
| `nautobot-plugin-nornir` | `>=3.4.0,<4.0.0` | Newest release; requires `nautobot>=3.1.0`. |
| `libyang` (Python) | `>=3.3.0,<4.0.0` | See ADR-0016. |
| SR Linux `SRL_TAG` | `26.7.2` | Newest tag on `ghcr.io/nokia/srlinux` (same digest as `latest`). |
| SR Linux `SRL_TAG_PREVIOUS` | `25.10.5` | Last patch of the release about a year older. |
| containerlab | `ghcr.io/srl-labs/clab:0.83.0` | Newest release. |
| Template | `nautobot/cookiecutter-nautobot-app@d2f2e8bd2a224de36763139af18b86efaffdc849` | Commit baked in Phase 0. |

Both SR Linux tags publish `linux/amd64` and `linux/arm64` images, so the lab runs natively on Apple Silicon.

**Consequences:** The SR Linux tags are pinned in `lab/topology.clab.yml` (ADR-0022); changing them changes the SoftwareVersions the lab seeds. GC 3.1.0 is the floor for the GC source read in SPEC 9.4 (Phase 1).

---

## ADR-0016: libyang C library comes from the OS package; bindings stay on 3.x
**Status:** Accepted

**Context:** The `libyang` Python package ships only as an sdist and does not bundle the C library. The Nautobot 3.2.11 dev image is Debian 13 (trixie), which packages C libyang 3.12.2 (`libyang3`, `libyang-dev`). Building the bindings in that image: 5.1.0 and 4.0.0 fail with `#error "This version of libyang bindings only works with libyang soversion 4.2.2+"`; 3.3.0 builds and parses XML and JSON into RFC 7951 JSON.

**Decision:** Pin `libyang>=3.3.0,<4.0.0` in `yang-adapters` and `apt-get install libyang-dev` in `development/Dockerfile`. Do not build C libyang from source.

**Consequences:** Installs work wherever a distro ships libyang 3.x (`apt install libyang-dev`), which keeps install simple (MH-1). Moving to bindings 4.x+ needs C libyang 4.2.2+, either from a newer distro or a source build; revisit when Debian ships it.

---

## ADR-0017: SR Linux NETCONF is available in both pinned releases
**Status:** Accepted

**Context:** SPEC 16 asks whether the pinned tags support a NETCONF server. The containerlab SR Linux kind documentation states that from SR Linux 24.7.1 onwards NETCONF is enabled on port 830, and Nokia documents the `netconf-server` / `ssh-server mgmt-netconf` configuration. SR Linux NETCONF is XML-only and has no notifications or actions.

**Decision:** Treat NETCONF as available on both `SRL_TAG` and `SRL_TAG_PREVIOUS`. The lab startup configs enable gNMI (port 57400), NETCONF (port 830) and OpenConfig management mode explicitly instead of relying on containerlab defaults. NETCONF lab tests run; they are not skipped.

**Consequences:** gNMI and NETCONF can both be exercised in Phase 1. Whether SR Linux NETCONF can serve OpenConfig models (not only native) is unverified; Phase 1 discovery records it, and MH-8 protocol auto-selection must handle a protocol that only serves one model family.

---

## ADR-0018: Lab wiring, seeding and credentials
**Status:** Accepted

**Context:** Nautobot runs in Docker Compose; containerlab runs as a container (SPEC 14.2). Docker isolates bridge networks, so Nautobot cannot reach lab nodes on containerlab's default management network.

**Decision:**

- `development/docker-compose.clab.yml` defines a named network `gcyang-lab-mgmt` (`172.24.24.0/24`) and attaches `nautobot` and `worker` to it. The topology reuses that network; nodes get static addresses `srl1` = `.11`, `srl2` = `.12`. Compose services get dynamic addresses (Docker assigns the lowest free ones); containerlab rejects static node addresses outside a reused network's `ip_range`, so the network sets none.
- `srl1` runs `SRL_TAG_PREVIOUS` and `srl2` runs `SRL_TAG`, so the upgrade impact report (MH-7) always has two versions.
- Seeding runs `development/lab_seed.py` as a script in the Nautobot container (it calls `nautobot.setup()` first). Piping it into `nbshell`, as the template does for `development/app_config_schema.py`, breaks on blank lines inside functions because the shell reads line by line. Lab-only code stays out of the installable app package.
- Nodes keep containerlab's default SR Linux credentials. Nautobot reads them through a Secrets Group backed by the environment variables `NAUTOBOT_YANG_LAB_USERNAME` and `NAUTOBOT_YANG_LAB_PASSWORD` from `development/creds.env`.
- The containerlab service does not mount the host `/etc/hosts`; the lab uses fixed IPs instead of host-file names.
- The compose add-on sets `GC_EXTENSION_YANG_LAB=1` in the Nautobot containers, so lab tests run whenever the lab network is attached. Superseded by ADR-0040.

**Consequences:** `invoke lab-up` is one command. It was verified on Docker Desktop for Mac (LinuxKit `7.0.14`) up to the point where the nodes boot. containerlab deployed from its container, the named network and static IPs worked, and the seed and `lab-down` ran end to end. SR Linux's management network-instance then fails on that kernel (`net_inst_mgr`: veth `File exists`), and a standalone SR Linux container fails the same way. On a Linux Docker host (Ubuntu 22.04, kernel 5.15, x86_64), `invoke lab-up` and `invoke integration-tests` pass end to end, with both nodes answering on gNMI and NETCONF. `lab-up` waits for Nautobot's first-start migrations before seeding. Anyone who adds the add-on to `compose_files` permanently also runs the lab tests in `invoke unittest`; that is intended, since the lab is then attached.

---

## ADR-0019: ncdiff is a reference, not a dependency
**Status:** Accepted

**Context:** SPEC 15.3 asks whether `ncdiff` (Cisco, Apache-2.0) can produce remediation payloads. Phase 0 spike with `ncdiff` 26.5: it is maintained (six PyPI releases in 2026) and produced a correct, list-key-aware edit-config diff offline. But it is XML-only; it compiles YANG with pyang (a second engine next to libyang); it hard-depends on `ncclient`, `pyang`, `lxml` and `paramiko`; offline use needs private-attribute workarounds because the supported flow is a live `ModelDevice`; and its gNMI and RESTCONF output was removed in 2018.

**Decision:** Do not depend on `ncdiff`. Implement diff-to-payload in `yang-adapters` on libyang data trees, rendering both gNMI SetRequests and NETCONF edit-config from one diff. Use ncdiff's operation options (merge/create/replace/delete, minimum vs replace, replace depth) as a design reference for Phase 3.

**Consequences:** One schema engine (ADR-0002) and fewer dependencies. Phase 3 owns payload generation and needs golden tests for both encodings.

---

## ADR-0020: OpenConfig featureprofiles seeds the control catalog
**Status:** Accepted

**Context:** SPEC 15.3 / SH-2 ask whether `openconfig/featureprofiles` (Apache-2.0) can seed catalog paths and vendor gaps. It is a Go/Ondatra test repository with no releases. Most test READMEs carry a machine-readable `paths:` YAML block (OpenConfig paths per feature), and `metadata.textproto` files record per-vendor deviations (many include Nokia, at vendor rather than release granularity). It has usable paths for NTP, remote syslog, AAA/TACACS+, login banner and part of SSH; none for NTP authentication, SNMP or management HTTP.

**Decision:** Not a runtime dependency. In Phase 1.5, extract the README path blocks from a pinned commit into the app's catalog/pack fixtures, keeping Apache-2.0 attribution (source path and commit SHA) on each control. Use the Nokia deviations as hints when reviewing SR Linux mappings.

**Consequences:** Faster, licensed seed data for about half the catalog. The remaining controls, and all native SR Linux paths, come from the lab mapping (Phase 1.5). Refreshing the seed is a manual, SHA-pinned step.

---

## ADR-0021: Intended differences from the cookiecutter template
**Status:** Accepted. The Nautobot version floor is superseded by ADR-0050.

**Context:** SPEC 14.0 makes `nautobot/cookiecutter-nautobot-app` (`nautobot-app/`) the source of truth for layout. Verification: bake the template from this repo's `.cookiecutter.json` at the commit in ADR-0015 and diff against the repository.

**Decision:** These differences are intended; anything else is drift:

- **Distribution name** `nautobot-app-golden-config-extension-yang` (ADR-0010). The template derives it from `app_slug`, which is `golden-config-extension-yang` here so that `project_slug`, `base_url`, image names and the compose project keep the template's form. `__init__.py` reads `__version__` from the distribution name.
- **Version floors**: Python 3.11 and Nautobot 3.2.11 (template: 3.10 and 3.1.0) in `pyproject.toml` (dependencies, classifiers, ruff `target-version`), `tasks.py`, `invoke.example.yml`, `invoke.mysql.yml`, `development/Dockerfile` and docs. The `tomli` dev dependency (Python < 3.11 only) is removed.
- **Dependencies**: `nautobot-golden-config`, `nautobot-plugin-nornir` and the `yang-adapters` path dependency; ruff per-file ignores for `yang-adapters/tests`.
- **Dev image**: `development/Dockerfile` installs `libyang-dev` in the "safe to modify" section (ADR-0016).
- **Dev config**: `development/nautobot_config.py` enables Golden Config and nautobot-plugin-nornir (Secrets Group credentials).
- **Additions**: `yang-adapters/` (ADR-0012), `lab/`, `development/docker-compose.clab.yml` (opt-in; default `compose_files` unchanged), `development/lab_seed.py`, `development/lab_reachability.py`, and the invoke tasks `unittest-adapters`, `lab-up`, `lab-down`, `lab-status`, `integration-tests`. No template task is renamed or changed.
- **CI**: the test matrix floors move to Python 3.11 / Nautobot 3.2.11, and the lab integration job is a separate workflow file.
- **Docs**: content replaces template placeholders; `dev/prior_art.md` is added to the Developer Guide; release notes start at `version_0.1.md` to match version `0.1.0a0`.

**Consequences:** Template updates can be applied by re-baking and re-applying this list.

---

## ADR-0022: SR Linux tags are pinned in the topology, not a committed `lab/.env`
**Status:** Accepted (supersedes the `lab/.env` wording in SPEC 14.2)

**Context:** SPEC 14.2 places the SR Linux tag pins in `lab/.env`. The template `.gitignore` ignores `.env` files and the NTC security standard forbids committing them, but CI's lab job needs the pins in the repository.

**Decision:** Pin the tags as defaults in `lab/topology.clab.yml` (`${SRL_TAG:=26.7.2}`, `${SRL_TAG_PREVIOUS:=25.10.5}`). `lab/.env` remains optional and gitignored, for local overrides only; the containerlab service loads it when present, and the lab tasks read the same defaults and overrides to seed matching SoftwareVersions.

**Consequences:** No `.env` file is committed and the lab works from a fresh clone. Bumping a pin is a one-line topology change.


## ADR-0023: Read-only gNMI and NETCONF adapters, canonical paths and lab fixtures
**Status:** Accepted

**Context:** Phase 1 needs schema discovery and config reads over gNMI and NETCONF, checked against the SR Linux lab (25.10.5 and 26.7.2) before any app code depends on them.

**Decision:**

- `yang-adapters` uses `pygnmi` (0.8.x) for gNMI and `ncclient` (0.7.x) for NETCONF. `ncclient` is already in the Nautobot dependency tree; `pygnmi` is new. The app reaches them only through `GnmiAdapter` / `NetconfAdapter`. `set_config` raises `NotImplementedError` until remediation.
- Canonical paths use the RESTCONF api-path style (`module:node/child[key=value]`, module repeated only where it changes). gNMI paths drop the module names and take origin `openconfig` for `openconfig-*` modules and the native origin otherwise; SR Linux returns an empty native `/system/ntp` and the OpenConfig tree only under that origin.
- NETCONF reads send one `get-config` with a complete `<filter type="subtree">` element, because paths from several modules give several roots and ncclient's tuple form accepts only one. Namespaces come from the device's own YANG library.
- NETCONF discovery reads RFC 8525 `/yang-library` and keeps the module-set the running datastore maps to, including import-only modules. gNMI discovery reads `CapabilityResponse`; SR Linux reports model names as `<namespace>:<module>`. The schema fingerprint is a sha256 over protocol and each module's name, revision, features, deviations and import-only flag.
- Device responses from both lab tags are recorded as fixtures by `yang-adapters/tests/fixtures/record_srlinux.py`, with password values redacted and the 4-5 MB YANG library replies gzip-compressed. Unit tests run against fixtures; live tests run only with `GC_EXTENSION_YANG_LAB=1`.
- pylint introspects `lxml` (`extension-pkg-allow-list`) instead of flagging every `etree` member.
- Device XML is parsed with `lxml` because `ncclient` already depends on it; the parser disables entity resolution and network access, so a hostile reply cannot read local files or reach other hosts.

**Consequences:** The same release gives the same module revisions over both protocols on both lab nodes (checked by the lab tests). The fixtures change when the lab tags are bumped and must be re-recorded then.

## ADR-0024: Lab CLI-to-path mapping on srl2
**Status:** Accepted

**Context:** SPEC Phase 1.5 step 3 maps each catalog control to YANG paths by applying its CLI on a lab device and diffing config snapshots. It was pulled forward into Phase 1 so the Phase 1 catalog uses lab-proven paths. It is the only tool in Phases 0-2 that changes device config.

**Decision:**

- `invoke lab-map-controls` runs `development/lab_map_controls.py` in the dev container. It is hard-wired to `srl2` (`172.24.24.12`) and is not part of the app or of `yang-adapters`' `Adapter` API; `set_config` stays unimplemented.
- CLI goes over SR Linux JSON-RPC on HTTPS (so the `http-management-disabled` control cannot cut the tool off), each batch in a private candidate. Before mapping, the tool generates a configuration checkpoint; after every control it reverts to it and stops unless a fresh snapshot equals the baseline. The checkpoint is cleared at the end.
- Snapshots are gNMI `Get` (config, JSON_IETF) of `/` and `openconfig:/`. `yang_adapters.mapping.diff` turns two snapshots into canonical paths; added or removed subtrees are reported once at their root. List keys are inferred as the leading members that identify every entry (RFC 7950 defines keys first), which a reviewer confirms.
- Controls live in `lab/mapping/controls.yml` with optional `precondition` CLI (to make a compliant lab non-compliant first) and `na` reasons. `{secret}` placeholders get random values per run. Results redact secret leaves and any encrypted or hashed value.

**Consequences:** Mappings are reproducible from the repository, and the reviewed results feed the benchmark pack. Results are per SR Linux release and are regenerated when the lab tag changes.


## ADR-0025: Golden Config 3.1.0 integration points (source review)
**Status:** Accepted

**Context:** CLAUDE.md and SPEC 9.4 require reading the pinned GC source before writing integration code. Read in the dev image: `nautobot_golden_config` 3.1.0, `nautobot_plugin_nornir` 3.4.0, Nautobot core `dcim.SoftwareVersion`.

**Findings:**

- `ComplianceRule` (`models.py`) is unique on `(feature, platform)`, with `config_type` in `cli` / `json` / `xml` (`ComplianceRuleConfigTypeChoice`), `match_config`, `config_ordered`, `config_remediation` and `custom_compliance`. A one-to-one `YangRuleExtension` fits without changing GC (ADR-0004).
- Custom compliance: `PLUGINS_CONFIG["nautobot_golden_config"]["get_custom_compliance"]` is a dotted path imported into `FUNC_MAPPER["custom"]` at import time. `ConfigCompliance.compliance_on_save()` calls it as `func(obj=<ConfigCompliance>)` for rules with `custom_compliance=True`; it must return `compliance`, `compliance_int`, `ordered`, `missing`, `extra`. Custom remediation uses `get_custom_remediation` the same way.
- Q1, JSON storage: the compliance job (`nornir_plays/config_compliance.py`) reads the backup and intended files from the Git repositories named by the device's `GoldenConfigSetting` (`backup_path_template`, `intended_path_template`), parses each whole file with `json.loads`, and selects top-level keys listed in `match_config`. `GoldenConfig.backup_config` / `intended_config` keep the latest text in the database.
- Q2, mixing: `get_config_element` parses the device's single backup file per rule type, so a JSON rule against a CLI backup fails with `E3002`. This confirms the SPEC constraint for Phase 2.
- Credentials: `nautobot_plugin_nornir.constants.NORNIR_SETTINGS["credentials"]` names the credentials class; `get_device_creds(device)` returns `(username, password, secret)` from the device's Secrets Group.
- `dcim.SoftwareVersion` is unique on `(platform, version)`; `Device.software_version` is a nullable FK.

**Decision:** Phase 1 reads devices through `yang-adapters` with credentials from the configured nornir credentials class, without nornir plays (discovery targets one representative device per SoftwareVersion and protocol). Pre-flight reads intended data from `GoldenConfig.intended_config`. `YangRuleExtension` is a one-to-one with `ComplianceRule`; the custom compliance function is a Phase 2 deliverable.

**Consequences:** No GC code is forked or patched. Phase 2 has to solve Q2 (CLI and YANG rules on one device) before mixed-device compliance works.

## ADR-0026: Compiling vendor module sets with libyang
**Status:** Accepted

**Context:** Compiling SR Linux 25.10.5 and 26.7.2 schemas fetched from the lab exposed behaviour that the RFC 8525 YANG library alone does not describe.

**Decision:** `yang_adapters.schema.compile_modules`:

- feeds every source to libyang through its module callback (no files), so imports resolve from the store and unresolved names are reported as missing imports;
- implements the whole import closure of the in-scope modules and their deviation modules, because libyang requires modules whose identities and features are referenced to be implemented;
- enables, per module, only the reported features that module (or its submodules) defines; SR Linux lists features under the modules that use them, not the module that defines them;
- implements everything first and compiles once (`explicit_compile`), so load order does not matter;
- rewrites a `deviate delete { default "pfx:ID"; }` whose target default is the equivalent `"ID"` (SR Linux `openconfig-srl-deviations` has one) and reports a warning; any other module libyang rejects is left out, reported as an error, and the rest compiled.

In-scope modules are those named in catalog paths, plus their deviation modules and import closure. Modules that only augment from outside a catalog path are not pulled in; catalog paths name augmenting modules where they occur.

**Consequences:** Both lab releases compile with Nokia's OpenConfig deviations applied. That is what shows `openconfig-system:system/ntp/ntp-keys` as not supported on 25.10.5 and added in 26.7.2; without the deviations the two releases looked identical on the catalog. Fetching scope over one NETCONF session takes about 25 seconds per release on the lab.

## ADR-0027: App data models: differences from SPEC section 5
**Status:** Superseded by ADR-0044

**Context:** Implementing the seven SPEC section 5 models against Nautobot 3.2 conventions and MH-8 needed a few changes and additions.

**Decision:**

- `SchemaMember.deviations` is a list of module names, not an M2M to `YangModule`. Deviation modules are members of the same SchemaSet, so a name is unambiguous within the set and already part of its fingerprint. An M2M would need an explicit through model and would point at a module revision that the name already identifies.
- New model `YangPlatformSetting` (one per Platform) holds the default protocol for YANG rules. Discovery sets it from the protocols that worked, preferring gNMI, then NETCONF, then RESTCONF. `overridden` marks a user's choice, which discovery then leaves alone. `YangRuleExtension.protocol` empty means "use this default" (MH-8).
- `SchemaMember.in_scope` marks catalog-scope modules (SPEC 6.0); only those have source stored and compiled. `YangModule` rows outside the scope are inventory rows with empty `source` and `sha256`. `YangModule` is unique on `(name, revision, sha256)`, so a same-revision source change is a second row, listed by `conflicting_revisions`.
- `SchemaSet` gains `compile_status = pending` (before the compile runs) and `missing_imports`, a list of module names.
- `SchemaSet.fingerprint` hashes the module set (SPEC 5's fingerprint, stored as `inventory_fingerprint`) together with the SHA-256 of each in-scope source. With SPEC 5's fingerprint alone, a new version advertising the same names and revisions reused the old version's SchemaSet without fetching anything, so a source changed under an unchanged revision went unseen (MH-7). Discovery skips the fetch only when the version is already bound to a set with the same inventory fingerprint.
- `TrackedPath` gains `leaf_type`, used by the upgrade impact report to flag type changes.
- `ModuleAdoption.review_detail` holds the path diff recorded for `needs_review`. `adopted_by`, `adopted_at` and `review_detail` are not editable: the edit view and the API serializer set `adopted_by` when the status changes, and the model stamps `adopted_at`. Bulk edit cannot set `adopted_by`, so it does not offer the status.
- `SchemaBinding` uniqueness with an empty `device_type` is enforced in `clean()`, because the database treats NULLs as distinct.
- `YangModule`, `SchemaSet`, `SchemaMember` and `TrackedPath` are written by discovery. Their UI and API offer read and delete only.
- On delete: members, adoptions and tracked paths go with their SchemaSet; bindings go with their SoftwareVersion or DeviceType; `discovered_from` and `adopted_by` are cleared. Modules and SchemaSets in use are protected.

**Consequences:** Deviation lookups ("what deviates X in this set") are a filter on member names. Protocol auto-selection has a place to live that a user can override without touching every rule.

## ADR-0028: Schema discovery job
**Status:** Superseded by ADR-0044

**Context:** SPEC 6.1 describes discovery per protocol. On SR Linux, NETCONF serves module source (`get-schema`), features and deviations; gNMI Capabilities lists module names and revisions only.

**Decision:**

- The `Discover YANG Schemas` job picks one representative device per selected Software Version (first by name with a primary IP and a platform network driver) and discovers it over NETCONF, then gNMI. Credentials come from the nautobot-plugin-nornir credentials class, as Golden Config's own jobs get them.
- gNMI SchemaSets compile from the sources NETCONF fetched from the same device in the same run, with the features and deviations NETCONF reported, and say so in the compile log. Without NETCONF they use stored sources of the same name and revision and compile without deviations, also logged. The public-catalog fallback of SPEC 6.1 step 2 is not built: SR Linux serves every in-scope source over NETCONF. It is an open question for platforms that do not.
- Each protocol runs in its own transaction. A failure (connection, RPC, database) is logged on the job, rolls back that protocol's rows and does not stop the other protocol or device. The job fails when no protocol worked for a device.
- Where the YANG library lists a module twice (an implemented revision and an older import-only one), the implemented revision is fetched and in scope; the import-only revision is an inventory row.
- Carry-forward compares against the version's previous binding, or for a new version, the platform's most recently discovered SchemaSet for the protocol.
- The platform default protocol is the most preferred protocol that worked (gNMI, NETCONF, RESTCONF), unless a user set it.

**Consequences:** Discovering both lab releases takes about 28 seconds per device. Run against the lab, discovery flagged three OpenConfig modules whose source differs between SR Linux 25.10.5 and 26.7.2 under the same revision date, among them `openconfig-mpls@2024-06-19`, where 26.7.2 adds `presence "presence"; // SRL deviation` to a container in place.

## ADR-0029: YANG tab, verification probes, upgrade impact and pre-flight
**Status:** Accepted; superseded in part by ADR-0044 (module adoption and tracked path rows)

**Context:** SPEC 6.2 and 6.3 add review and validation on top of discovery. SPEC 5 says path indexes are not stored.

**Decision:**

- The path index of a SchemaSet is compiled from stored sources on demand and cached in the Django cache under the SchemaSet fingerprint for a day. The fingerprint changes when a module or source changes, so a cached index is never stale.
- The YANG tab is a `DistinctViewTab` on Software Version, the way Golden Config adds its compliance tab to Device. Bulk adopt and ignore post to one view that needs `change_moduleadoption`, restricts the adoptions to those the user may change, and sets `adopted_by` only on a status change, as the edit form and API do.
- A verification probe is one configuration Get per tracked path. A reply with no update, an empty value or an empty `<data>` element is **empty**; this matches what SR Linux returns for an unset path over gNMI and NETCONF. A failed Get is **error** for that path only; a failed connection marks every path **error**.
- The upgrade impact report compares the two SchemaSets' indexes below the catalog paths with `schema.compare`, the same comparison carry-forward uses. Rules are affected when their canonical path is above or below a changed path.
- Pre-flight validates each top-level member of the intended data separately, so one module's errors do not hide another's, and members of modules outside the SchemaSet are reported as out of scope instead of failing. It validates against the binding for the platform's default protocol.
- Device XML replies are parsed by one hardened lxml parser in `yang_adapters.xmlsafe` (no entity resolution, no network).

**Consequences:** The first view of a SchemaSet's paths compiles its modules (about one second for the SR Linux catalog scope); later views use the cache. Pre-flight cannot check constraints that need the whole configuration, because intended data usually covers part of it.


## ADR-0030: Phase 2 builds on the Golden Config YANG rule type (nautobot-app-golden-config#1185)
**Status:** Superseded by ADR-0043

**Context:** SPEC Q1 (where structured backups live) and Q2 (CLI and YANG rules on one device) were open for Phase 2. The SPEC prefers an upstream GC change (ADR-0008 items 1–3) over a parallel pipeline in this app. Draft PR nautobot/nautobot-app-golden-config#1185 adds a `yang` config type: one RESTCONF-style path per rule, a backup file and an intended Jinja snippet per path, per-path compliance, and platforms that mix `yang` rules with CLI, JSON or XML rules. Backups come from a dispatcher method, `get_yang_config(paths)`, set per platform with GC's `custom_dispatcher`. As drafted, `ComplianceRule.clean()` allowed one `yang` rule per `module:container` per platform, so OpenConfig NTP, SSH, AAA, banner and logging (all under `openconfig-system:system`) could not be separate rules.

**Decision:**

- The dev environment tracks the PR branch: `nautobot-golden-config` is a git dependency on `yang-compliance`, and `poetry.lock` pins the resolved commit. Released GC is used again once #1185 ships.
- #1185 was changed upstream to name each rule's files after the full path below the server root (`<container>/<module>[/<subpath>].json`), to check uniqueness on those files, and to expect the RFC 8040 top-level key of the target node in intended snippets. Each catalog control can then be its own rule.
- This app does not build its own backup job, intended store or compliance loop. It adds what is YANG-specific: a `get_yang_config` dispatcher for `nokia_srl` over gNMI and NETCONF (through `yang-adapters`), libyang normalization, normalization-aware compliance through GC's `get_custom_compliance` hook, rule authoring from discovered paths, human-readable intended validation against the device's SchemaSet, and drift acceptance.
- GC's own `yang` extra and `yang_models_path` validation are not used: validation uses the SchemaSet bound to the device's software version.

**Consequences:** Q1 and Q2 are answered by GC: backups and intended documents live in GC's Git repositories, one file per rule path, and mixed platforms work. Until #1185 is released, installing this app needs the GC branch. Remediation for `yang` rules stays out of scope, as in #1185.

## ADR-0031: YANG backups and compliance through GC's dispatcher and custom compliance hooks
**Status:** Accepted; superseded in part by ADR-0043 (`YangRuleExtension` and `get_yang_config`; normalization, masking and compiled-schema caching still apply)

**Context:** ADR-0030 leaves three things to this app for GC `yang` rules: reading each rule path from the device, normalizing it, and comparing it with the intended snippet. GC calls `get_yang_config(task, logger, obj, paths)` on the platform's `custom_dispatcher` class and writes one file per path, and it calls the `get_custom_compliance` function for rules with `custom_compliance` set. The custom function receives every rule type a platform has, not only `yang`.

**Decision:**

- `NokiaSrlYang` extends nornir-nautobot's `NetmikoDefault` (CLI backups keep working) with `get_yang_config`. Paths are grouped by protocol and gNMI origin, one `get_config` per group, against the SchemaSet bound to the device's software version. A group that fails records its paths in `failed`; the call raises only when no path could be read.
- Backups are normalized (state dropped, lists sorted, defaults stripped unless a rule says otherwise) and secret leaves are masked to `<masked>` before GC writes them, so password hashes never reach the backup repository. Compliance applies the same masking to intended, so a secret compares as set or not set.
- `get_custom_compliance` handles `yang` rules: it validates intended against the SchemaSet with readable messages (non-compliant with the messages in `missing` when invalid), normalizes it, applies the rule's masking and ignored paths to both sides, and reuses GC's `yang` comparison. Other rule types go to GC's own function for their type.
- `YangRuleExtension` is optional per rule and now extends `yang` rules. `canonical_path` may be empty (derived from `match_config` with the schema); when set it must be the same path. Saving an extension turns on `custom_compliance` for the rule.
- Compiled SchemaSets are cached per process by SchemaSet and fingerprint, with a lock per entry because a libyang context is not thread-safe and Nornir runs devices in threads.

**Consequences:** A deployment sets two GC settings (`custom_dispatcher` for `nokia_srl` and `get_custom_compliance`); the getting-started guide shows both. Every `yang` rule needs `custom_compliance` on so normalization applies; rules created through this app's authoring flow get it automatically.

## ADR-0032: Rule paths extend the discovery scope; paths outside the schema fail
**Status:** Accepted

**Context:** SPEC 6.0 scopes source fetching and compilation to the control catalog and lets users pull a module into scope. libyang's non-strict parse drops data of modules a context does not have, so a backup of a rule path outside the compiled scope read as `{}`. On the lab that made a configured native NTP container (`srl_nokia-ntp`, not a catalog module) look empty: a false "compliant" whenever intent was also empty.

**Decision:**

- The discovery scope is the catalog's paths plus the paths of the platform's `yang` rules (`rules.scope_paths`). Creating a rule on any path is how a module is pulled into scope; no separate setting.
- Discovery does not reuse a version's bound SchemaSet when it lacks an advertised module the scope now names, even if the inventory is unchanged. The next discovery fetches and compiles it, and tracks the rule path for verification.
- Backups, compliance and intended validation check that the rule path is in the compiled schema (`normalize.require_in_schema`) and fail the path with a message naming the fix, instead of reading it as empty.

**Consequences:** A new rule on an out-of-scope path fails its first backup with "not in the schema set ... run Discover YANG Schemas again" until discovery runs; after that it works. SchemaSets of a platform with extra rules have a larger scope, so their fingerprints differ from a catalog-only SchemaSet of the same release.

## ADR-0033: Lab Golden Config setup, SR Linux snippet pack, and CLI rules on SR Linux
**Status:** Accepted; superseded in part by ADR-0043 (CLI rules and the `NETWORK_DRIVERS` mapping on SR Linux, per-path snippets)

**Context:** MH-1 asks for `invoke lab-up` to give a working demo and a getting-started guide that reaches compliance results without code. Golden Config needs backup, intended and Jinja repositories, and Nautobot clones Git repositories over HTTP(S) only; Golden Config also pushes to two of them. MH-3 needs CLI rules on the same SR Linux device, and netutils has no SR Linux config parser, so Golden Config's CLI compliance cannot section SR Linux configuration.

**Decision:**

- The opt-in lab compose add-on runs a `git` service (`development/lab_git_server.py`): `git http-backend` behind a small threaded WSGI server, unauthenticated, on the compose network only. It seeds `jinja.git` from the app's snippet pack and `lab/golden-config/jinja/` on every start. It is development tooling and is not part of the app.
- `lab_seed.py` creates the three Git repositories, a SoT aggregation query, a Golden Config setting scoped to the lab devices, the security baseline config context (`lab/golden-config/config_context.yml`) and two CLI rules. YANG rules come from the "Import YANG Control Pack" job, so the getting-started guide exercises the no-code path.
- The app ships a snippet pack per network driver under `catalog/snippets/<driver>/`, laid out as Golden Config's Jinja repository expects for `yang` rules, rendering each control from a vendor-neutral `security_baseline` config context. Secrets render as `<masked>`: compliance compares them as set or not set.
- The lab's intended data is a hardened baseline the integration tests apply with `lab/golden-config/baseline.cli`; the lab's startup configs stay unhardened so `lab-map-controls` still sees each control's change, and a fresh lab shows drift to remediate or accept.
- SR Linux CLI backups use `info flat` (config context `config_command`, read by nornir-nautobot's Netmiko dispatcher), and Nautobot's `NETWORK_DRIVERS` setting maps `nokia_srl` to netutils' generic `linux` parser, which sections one-line-per-leaf configuration correctly. A netutils SR Linux parser is an upstream candidate (ADR-0008); the getting-started guide documents the setting.

**Consequences:** `invoke lab-up` gives a complete Golden Config setup. Users outside the lab copy the snippet pack into their own Jinja repository and add the `NETWORK_DRIVERS` entry if they want CLI rules on SR Linux.

## ADR-0034: Control packs, coverage, CLI-to-path finder and path suggestions
**Status:** Accepted; superseded in part by ADR-0046 (pack import job, coverage report, Create YANG Rule page)

**Context:** Phase 1.5 needs pack import, a coverage report and a CLI-to-path finder (MH-4). Phase 4 adds path suggestions (Q5: prefer verified OpenConfig, fall back to native). SPEC 6.4 asks for one source path per feature per platform.

**Decision:**

- The reviewed catalog (`catalog/controls.yml`) is the pack. "Import YANG Control Pack" creates a ComplianceFeature per control (slug = control id), a `yang` ComplianceRule and a YangRuleExtension. It never replaces a rule of another config type, and replaces another path only with `overwrite`. A control whose rule needs list keys the schema path cannot carry has a `rule_path` (the JSON-RPC control targets `network-instance[name=mgmt]`).
- SPEC 6.4's one-path-per-feature-per-platform is Golden Config's own `(feature, platform)` uniqueness on ComplianceRule; nothing is added.
- The reviewed lab mappings ship in `catalog/mappings/<driver>.yml`. The finder ranks those first, then schema search over the platform's SchemaSets, so it works without a device for mapped lines. Results order by relevance, then verified, then OpenConfig: Q5's preference applies between equally relevant paths and never hides a better native match.
- Rule authoring ("Create YANG Rule") takes a path from the platform's schema, with suggestions from the finder, and refuses unverified paths unless the user ticks "Allow an unverified path" (MH-6).

**Consequences:** Pack, coverage and finder work for any network driver the catalog maps; v1 ships SR Linux only (ADR-0013).

## ADR-0035: Drift acceptance on any Golden Config compliance result
**Status:** Superseded by ADR-0047

**Context:** SH-1 asks to accept a non-compliant result as a documented exception recording who, why and expiry, reported apart from unaccepted drift. Golden Config keeps one ConfigCompliance per device and rule and updates it in place on every run.

**Decision:** `DriftAcceptance` references a ConfigCompliance, with a reason and expiry, records the user who accepted it from the request (not an editable field, so it cannot name someone else), and records the missing and extra configuration it accepted. Its status is computed: active, expired, drift changed (the result's differences are no longer what was accepted) or resolved (now compliant). Only an active acceptance counts the result as accepted. It works for every rule type, not only `yang`. An "Accept Drift" button on Golden Config's compliance result page opens the form; the Drift Report splits results into compliant, accepted and unaccepted.

**Consequences:** Drift acceptance is generic and is a candidate to move upstream into Golden Config (ADR-0008); until then it lives here. Status is computed per row, so the report evaluates acceptances in Python rather than filtering in the database.

## ADR-0036: STIG XCCDF import produces a draft catalog
**Status:** Superseded by ADR-0047

**Context:** SPEC 10 Phase 1.5 step 1 imports benchmark rules (DISA STIG XCCDF parsed directly) as id, title, severity, CLI audit check and CLI remediation, and step 2 classifies them as config, state or manual. Mapping to YANG paths is proven on the lab and reviewed by a person (steps 3 and 4), so imported rules cannot become compliance rules directly.

**Decision:** `yang_adapters.benchmark.parse_xccdf` reads XCCDF 1.1 and 1.2 with the hardened XML parser (ADR-0029) and suggests a classification from the check wording. The "Import Benchmark (STIG XCCDF)" job attaches `draft_controls.yml`, in the lab mapping catalog's format: configuration rules under `controls` with the STIG fix text and an empty `cli` for the reviewer to fill, operational-state and manual rules under `not_automatable`. Nothing is created in Nautobot; reviewed controls reach the shipped catalog through `invoke lab-map-controls` and review, as the SR Linux catalog did.

**Consequences:** The classification is a suggestion; the reviewer moves rules between sections. CIS content is not parsed (SPEC 3: users bring their own licensed content in the same draft format).

## ADR-0037: YANG remediation lives in this app, gated by Nautobot approval workflows
**Status:** Superseded by ADR-0045

**Context:** Phase 3 pushes intended data: dry-run payloads in the UI, confirmed-commit (NETCONF) or one Set (gNMI), a failed push leaving the device unchanged, and only behind a Nautobot job with approval required. Golden Config's remediation and config plans are CLI text, and Golden Config #1185 refuses `config_remediation` on `yang` rules. Nautobot 3 replaced the job `approval_required` flag with approval workflows: a run creates a Scheduled Job, and an approval workflow definition for Scheduled Jobs whose constraints match the job holds it until approved. Dry runs of a job run immediately without a Scheduled Job.

**Decision:**

- The "Remediate YANG Drift" job plans, per device, the changes for each non-compliant YANG result from its normalized intended and actual documents: a container or leaf is replaced whole at the rule path, a list path without keys gets one replace per changed entry and one delete per extra entry, and an empty intended document deletes the node. Rules with ignored paths, invalid intended data or masked secrets (`<masked>` cannot be pushed) are not remediated, with the reason logged.
- Changes are grouped per protocol and gNMI origin. gNMI applies a group as one SetRequest, which servers apply atomically. NETCONF locks and clears the candidate, edits each change in (`replace`, or `remove` for deletes), validates, commits with a confirm timeout, reads the changed roots back over the session and only then confirms; any error cancels the pending commit and discards the candidate.
- A dry run (the default) shows every payload in the job log and as a file, with a digest of all payloads. A push requires both an approved run (the job checks that its Scheduled Job has an approved approval workflow, so removing the workflow definition does not remove the gate) and the dry run's digest, so the push applies exactly the payloads that were reviewed and approved.

**Lab evidence (SR Linux 26.7.2, srl2, under a checkpoint):** One gNMI SetRequest with 8 changes across native and OpenConfig paths applied, and all 8 controls became compliant; SR Linux accepts mixed origins in a Set, although it rejects them in a Get. The same 8 changes as one NETCONF confirmed commit applied the same way. A transaction that failed the device's leafref validation, over gNMI and over NETCONF, left every compliance result unchanged, and the next NETCONF push succeeded, so the candidate lock was released. The lab integration tests (`tests/integration/test_compliance_lab.py`) repeat this over gNMI and over NETCONF, with backups read over the same protocol, and check that a hardened node has no false positives. Remediation plans from Golden Config's stored compliance results, so they must be current: run backup and compliance before the dry run.

**Consequences:** A device whose rules span protocols or gNMI origins gets one transaction per group; a failure stops the device's later groups, and earlier groups stay applied. YANG remediation is an upstream candidate for Golden Config's config plans once they support `yang` rules (ADR-0008).

## ADR-0038: RESTCONF adapter on the standard library, with YANG Patch
**Status:** Accepted

**Context:** Phase 4 adds a RESTCONF adapter. SR Linux has no RESTCONF server, so it is tested with mocked responses (ADR-0013). Adding an HTTP client dependency to `yang-adapters` changes the app's lock file. RESTCONF has no candidate datastore, so several PUT or DELETE requests would not be atomic.

**Decision:**

- `RestconfAdapter` uses `urllib` from the standard library over HTTPS with basic authentication, with TLS verification on by default.
- `discover` reads the RFC 8525 YANG library at `/data/ietf-yang-library:yang-library` and reuses the NETCONF parser. Module sources come from public catalogs, as for gNMI.
- `get_config` reads each path with `content=config` and assembles one RFC 7951 tree; a 404 means no data at that path.
- `set_config` sends one RFC 8072 YANG Patch (`replace` and `remove` edits) to `/data`, which the server applies completely or not at all.
- Discovery tries RESTCONF after NETCONF and gNMI; a device without RESTCONF records a failed RESTCONF attempt, and the platform default protocol prefers gNMI, then NETCONF, then RESTCONF (MH-8).
- The adapter data types moved from `yang_adapters.adapters.base` to `yang_adapters.types`. Modules such as `paths` and `normalize` need only the types; importing them from the `adapters` package loaded every transport, and with remediation imported by the transports that formed an import cycle. `yang_adapters.adapters` still re-exports the types.

Path suggestions (Q5) are the CLI-to-Path Finder's ranking (ADR-0034): relevance first, then verified, then OpenConfig.

**Consequences:** RESTCONF works without new dependencies. Its first live test will be on a platform outside v1's SR Linux scope.

## ADR-0039: NETCONF reads one path per request; per-path replies merge through libyang

**Status:** Accepted

**Context:** The lab integration tests found that SR Linux answers a NETCONF subtree filter with an empty `<data>` when any selection node in it matches nothing, so the paths that do match are lost too (RFC 6241 section 6 returns them). With one filter for every rule path, a rule whose path is unset on the device, such as a leaf at its default, made other rules' backups empty and their results false positives. Separately, the RESTCONF adapter and the gNMI reply assembly merged per-path documents with a dict merge that replaced lists, so two paths into different entries of one list kept only the last.

**Decision:**

- `NetconfAdapter.get_config` sends one `get-config` per path on one session and returns the replies inside one `<replies>` element. The remediation read-back uses the same method.
- `normalize.response_tree` parses each reply (NETCONF `<data>`, gNMI update, RESTCONF document) separately and merges the data trees with libyang (`lyd_merge_siblings`), which merges list entries by key. `RestconfAdapter.get_config` returns its per-path documents as a JSON list for this; the schema-unaware `normalize.merge` is removed.
- `probe.has_data` reads the wrapped NETCONF replies and RESTCONF's document list.

**Consequences:** A NETCONF backup costs one RPC per rule path on an open session, which is small next to the SSH session setup. Replies with list entries spread over several paths merge correctly for every protocol; `tests/test_normalize.py` checks the same configuration as per-path replies in all three encodings.

## ADR-0040: Lab tests run only from `invoke integration-tests`

**Status:** Accepted. Supersedes the `GC_EXTENSION_YANG_LAB` bullet of ADR-0018.

**Context:** ADR-0018 set `GC_EXTENSION_YANG_LAB=1` on the Nautobot and worker containers whenever the containerlab compose add-on is in `compose_files`. With the lab up, `invoke unittest` then also ran the lab suites, which change srl2 (under a checkpoint). That breaks the guardrail that lab tests stay out of the default unit run, and it surprised the review run: a unit run pushed to srl2.

**Decision:** The compose add-on only attaches the containers to the lab network. `invoke integration-tests` passes `GC_EXTENSION_YANG_LAB=1` for its own runs (the app's `tests/integration` and the library's integration tests) with `docker compose exec --env`.

**Consequences:** `invoke unittest` never touches the lab, with or without the add-on. Running a lab test on its own needs the flag on the command, for example `docker compose exec --env GC_EXTENSION_YANG_LAB=1 nautobot nautobot-server test <label>`.

## ADR-0041: Device verification is set per device through nautobot-plugin-nornir connection options

**Status:** Accepted.

**Context:** Every adapter sends the device's Secrets Group credentials. gNMI and NETCONF skipped certificate and host-key checks, while RESTCONF checked certificates. Users need to turn verification on device by device as certificates and host keys are rolled out, and they already set per-device connection settings for other drivers through nautobot-plugin-nornir. pygnmi also needs care: with verification on but no CA file, it downloads the device's own certificate and trusts it, which checks nothing.

**Decision:**

- The settings are the `extras` of the `gnmi`, `netconf` and `restconf` entries in nautobot-plugin-nornir's `connection_options`: `verify` and `ca_file` for gNMI and RESTCONF, `hostkey_verify` and `known_hosts_file` for NETCONF. `discovery.connection_options` reads them the way the plugin's inventory does: from its `PLUGINS_CONFIG`, with the device's config context replacing whole protocol entries when `use_config_context.connection_options` is on. The plugin merges these inside its inventory builder, with no function to call, so the app repeats those few lines.
- Verification is off unless the options turn it on, for all three protocols, so users adopt it one device at a time. An unknown `extras` key is a `YangSetupError` naming the keys allowed.
- The library adapters keep secure defaults (verification on); the app always passes explicit values.
- `GnmiAdapter` always passes a CA file to pygnmi when verifying: `ca_file`, or the system bundle from `ssl.get_default_verify_paths()`. `RestconfAdapter` uses the same file in its `ssl` context. A failed gNMI connection is a `ConnectionError` that keeps the original error and names the CA file and host to check, because gRPC reports a failed TLS handshake only as a timeout.
- `NetconfAdapter` verifies against `~/.ssh/known_hosts` through ncclient, or, given `known_hosts_file`, reads the host's key from that file with the standard library (plain and hashed entries) and pins it with `hostkey_b64`. Adding paramiko as a direct library dependency would change `poetry.lock` for no gain.
- The dev lab turns verification on for its devices with a config context (`lab/connection_options.yml`): containerlab's CA signs each node's certificate with its management IP, and `development/lab_known_hosts.py` records the nodes' NETCONF host keys during `invoke lab-up` and `invoke integration-tests`.

**Consequences:** Existing installs behave as before until they opt in; RESTCONF, which verified before, also needs the option now. Device verification lives with the other per-device connection settings users already manage, and a config context can turn it on for a site or role at a time. The app follows the plugin's key layout, so a change to that layout upstream needs a matching change here.

## ADR-0042: Make YANG accessible without overwhelming users

**Status:** Accepted

**Context:** Phases 0–4 built every SPEC section 5 model and gave most must-haves their own model, page or job: seven schema models, a rule extension, a platform setting, drift acceptance, a coverage report and six jobs. Setting up the lab demo from an empty database took 44 UI steps and eight job enables, and review found pages a long-time Golden Config user would not recognize.

**Decision:**

- The app exists to make YANG accessible to an organization: robust, but never overwhelming.
- Reuse Golden Config first (strengthens ADR-0009). If Golden Config has a model, form, job, hook or Git loader for a need, the app uses it, even when the fit is not perfect. Generic gaps go to ADR-0008, never into this app.
- Least astonishment: a Golden Config user recognizes every workflow. A new model, page, job or setting is built only when it names a user problem Golden Config cannot solve.
- Store little. Derive at run time what can be derived, and keep one row per thing users reason about.
- The UI follows Nautobot conventions. List views use the standard filter form and drawer, with no filter forms in card headers. Tool pages link to filtered standard list views instead of embedding searches. App navigation is one "YANG" group under the Golden Config tab.

**Consequences:** ADR-0043 to ADR-0047 apply this principle, and SPEC v0.9 is updated to match. ADR-0047 lists what was removed and why, so each item can come back on evidence.

---

## ADR-0043: YANG rules are Golden Config JSON rules, with no dependency on Golden Config #1185

**Status:** Accepted. Supersedes ADR-0004 and ADR-0030, and in part ADR-0031 and ADR-0033.

**Context:** Phase 2 was built on draft PR nautobot/nautobot-app-golden-config#1185 (ADR-0030), which adds a `yang` config type, per-path backup and intended files, and mixed rule types on one platform. The PR's author does not expect it to be accepted. `YangRuleExtension` (ADR-0004) repeats the rule's own path in `canonical_path`. Its other fields (protocol, gNMI origin, ignore paths, normalize options) were empty on every rule the control pack created. Released Golden Config keeps one backup and one intended file per device, parsed per rule type, so a JSON rule against a CLI backup fails with `E3002` (ADR-0025). A rule with `custom_compliance` on sends its comparison to the `get_custom_compliance` function.

**Decision:**

- A YANG rule is a standard Golden Config `ComplianceRule`: `config_type` is `json`, `custom_compliance` is on, and `match_config` holds the canonical path (for example `openconfig-system:system/ntp`). There is no extension model, and `YangRuleExtension` is removed.
- In v1 a platform is either CLI or YANG: all its rules are CLI rules, or all are JSON YANG rules. Mixed rule types on one platform are a future item (ADR-0047).
- A platform is a YANG platform when Golden Config's `custom_dispatcher` setting maps its network driver to one of the app's dispatcher classes. Every JSON rule on a YANG platform is a YANG rule.
- Backups come from Golden Config's "Backup Configurations" job. The app's `custom_dispatcher` class for the platform implements `get_config`. It reads every rule path of the platform over the device's protocol (ADR-0044) through `yang-adapters`, normalizes and masks the data as ADR-0031 describes, and returns one JSON document keyed by canonical path. Each key's value is the RFC 7951 document for that path, or `{}` when the device has nothing there. Golden Config stores it like any backup, and its JSON rules select their key by `match_config` without any change to Golden Config.
- A path the device's software version does not have is left out of the backup with a warning, and that rule's compliance result says the release does not support the path. A read the device fails still fails the whole backup, so a device error never looks like an empty configuration (ADR-0032).
- Intended configurations come from Golden Config's "Generate Intended Configurations" job. The pack ships one Jinja template per network driver. It renders a YAML document keyed by canonical path from the `security_baseline` config context, including one snippet per control. The dispatcher's `generate_config` renders it with Golden Config's own code, then stores it as JSON, so templates never have to produce JSON syntax.
- Compliance comes from Golden Config's job. `get_custom_compliance` validates the intended document of each rule path against the device's schema with readable messages, normalizes it the way backups are, and compares it with Golden Config's own JSON comparison. A validation failure becomes the result's message, so there is no separate validation job.
- Normalization is fixed in code: state is dropped, lists are sorted unless `ordered-by user`, defaults are stripped, and secret leaves are masked. Per-rule options are a future item.

**Consequences:** Installing the app needs released Golden Config only. The lab's SR Linux platform is YANG-only, so the lab's two CLI rules and the `NETWORK_DRIVERS` mapping from ADR-0033 are removed. A deployment configures `custom_dispatcher`, `get_custom_compliance` and `get_custom_remediation` (ADR-0045), and the getting-started guide shows all three.

---

## ADR-0044: One YANG schema per software version, with the protocol detected at discovery

**Status:** Accepted. Supersedes ADR-0027 and ADR-0028, and in part ADR-0001 (the protocol is no longer part of the key) and ADR-0029 (adoption and tracked paths).

**Context:** Discovery stored one SchemaSet per software version and protocol, linked by a SchemaBinding, plus:

- a SchemaMember row for every advertised module;
- a ModuleAdoption row per module and set;
- a TrackedPath row per rule path and set;
- a YangPlatformSetting holding the default protocol.

Two SR Linux releases produced 4 SchemaSets, 821 modules, 1,774 members, 28 adoptions (none used) and 54 tracked paths. Users ask one question per version: what does it support, and do my rules work on it? Operators also use one management protocol per software version, or per device type.

**Decision:**

- The app keeps one `YangSchema` per software version. An optional device type covers hardware-specific deviations, and the schema is unique on the pair. It holds:
    - the protocols that answered at discovery, and the protocol chosen for reads (gNMI, then NETCONF, then RESTCONF);
    - that protocol's advertised module inventory as JSON (name, revision, features, deviations);
    - the fingerprint;
    - the compile status, compile log and missing imports;
    - the verification status of each rule path as JSON (status, node kind, leaf type, detail, time checked).
- Discovery asks each protocol for its module inventory and keeps the answers in memory. It chooses the first that answered (gNMI, then NETCONF, then RESTCONF) and stores only that protocol's inventory. Sources come from whichever protocol serves them, which on SR Linux is NETCONF `get-schema` on the same device (as in ADR-0028).
- `YangModule` stores in-scope sources only (SPEC 6.0), deduplicated on `(name, revision, sha256)`. The schema's inventory refers to them by those keys, and out-of-scope modules exist only in the inventory JSON.
- After compiling the schema, discovery verifies every scope path (the catalog's paths and the platform's rule paths) with one configuration Get per path on the representative device. This replaces the "Verify YANG Tracked Paths" job.
- The protocol can be overridden per device in config context, under the app's key: `{"nautobot_golden_config_extension_yang": {"protocol": "netconf"}}`. It is read with the same precedence as ADR-0041's connection options. There is no platform setting model.
- These models are removed: SchemaSet, SchemaBinding, SchemaMember, ModuleAdoption, TrackedPath and YangPlatformSetting. The app is unreleased (0.1.0a0), so its initial migrations are rewritten instead of adding removal migrations. A development database is wiped and reseeded with `invoke lab-up`.
- The Software Version YANG tab shows the schema (protocols, compile status, modules in scope), the status of each rule path and the path browser. The YANG schema's "Upgrade Impact" tab compares it with another version's schema and runs pre-flight: it validates the stored intended configuration of each device on the source version against the target schema (MH-7), so pre-flight needs no job.

**Consequences:** Discovery stores about one row per version, plus the in-scope sources. Two versions with identical module sets each get their own schema, but share the stored sources. Switching a version to another protocol needs a new discovery, because the other protocol's inventory is not stored. Upgrade impact and pre-flight (MH-7) compare two versions' schemas, as before.

---

## ADR-0045: Remediation through Golden Config's custom remediation and config plans

**Status:** Accepted. Supersedes ADR-0037.

**Context:** ADR-0037 built a "Remediate YANG Drift" job with its own dry run, payload digest and approval check, because #1185 refused remediation on `yang` rules. Now that YANG rules are JSON rules (ADR-0043), Golden Config's own remediation path applies:

- a platform `RemediationSetting` of type custom calls `get_custom_remediation`;
- "Generate Config Plans" collects the remediation into a ConfigPlan;
- "Deploy Config Plans" pushes plans through the platform dispatcher's `merge_config`, and refuses plans that are not approved (`E3025`).

**Decision:**

- `get_custom_remediation` returns the planned changes for a non-compliant YANG result as JSON text: operation, canonical path and data. It follows ADR-0037's planning rules: replace at the rule path; for a list path without keys, one replace per changed entry and one delete per extra entry. Masked secrets and invalid intended data are not remediated, and the text says why.
- The config plan is the reviewable dry run. Deploy Config Plans calls the dispatcher's `merge_config`, which validates the plan against the device's schema and applies it with ADR-0037's transaction rules. gNMI applies one SetRequest per origin group. NETCONF uses the candidate datastore: validate, confirmed commit, read back, then confirm.
- `set_config` with `dry_run=False` can only be reached through Deploy Config Plans, which refuses unapproved plans (project guardrail). The docs tell deployments to also put a Nautobot approval workflow on the deploy job.
- The "Remediate YANG Drift" job and its payload digest are removed.

**Consequences:** Golden Config users remediate YANG rules the same way they remediate CLI rules. As with CLI plans, a plan's text can be edited before approval. ADR-0037's lab evidence still applies, because the transaction code does not change.

---

## ADR-0046: The control pack ships as Golden Config properties, and rules are created in Golden Config's form

**Status:** Accepted. Supersedes in part ADR-0034 (the pack import job, the coverage report and the "Create YANG Rule" page).

**Context:** The "Import YANG Control Pack" job creates features and rules from `catalog/controls.yml`, but Golden Config already loads compliance features and rules from a Git repository that provides "Golden Config properties". The coverage report and the "Create YANG Rule" page add screens Golden Config users do not know. The coverage page's only control is a platform filter.

**Decision:**

- The pack ships in the app as `catalog/pack/`, laid out as a Git repository: Golden Config properties (`golden_config/compliance_features/` and `golden_config/compliance_rules/`), one intended template per network driver (`nokia_srl.j2`) and its snippets (`snippets/nokia_srl/<control>.j2`, one per control). `python -m nautobot_golden_config_extension_yang.pack` generates the properties and the template from the reviewed catalog, and a unit test fails while the committed files differ. Users add the pack as a Git repository that provides Golden Config properties and Jinja templates. The import job is removed.
- The rules reference the platform by network driver (`platform_network_driver`), so the pack fits any platform name. Each rule has `config_type: json`, `custom_compliance: true` and `config_remediation: true`. The platform's remediation setting (type custom) is not in the pack, because Golden Config keys it by platform name.
- Rules are created and edited in Golden Config's ComplianceRule form. A Nautobot custom validator on `ComplianceRule`, registered by the app, checks JSON rules that have `custom_compliance` on and whose platform has a discovered YANG schema. It rejects a path that is not in those schemas, with a readable message naming the closest paths. Paths that are in the schema but not yet verified are allowed; their status shows on the YANG tab and in the finder (MH-6).
- The CLI-to-Path Finder stays (MH-4). Each result links to Golden Config's rule add form with the platform, config type, custom compliance and path already filled in.
- The coverage report is removed. The catalog and the docs list, per platform, the controls that need CLI or do not apply (MH-3, MH-5).

**Consequences:** The no-code path is: add the pack repository, run discovery, then run Golden Config's jobs. A rule on a platform with no discovered schema is accepted, and its backup fails with ADR-0032's message until discovery runs.

---

## ADR-0047: Removed features and future items

**Status:** Accepted for the removals. The future items are Proposed.

**Context:** ADR-0042 asks every model, page and job to justify itself. Review of the lab demo found several that a Golden Config user would not expect, or that no data used.

**Decision:** These are removed:

- Drift acceptance, the Drift Report and the "Accept Drift" button (SH-1, ADR-0035). The feature is generic, and a second exception system that Golden Config does not know about surprises its users. It is proposed upstream instead (ADR-0008 item 7).
- The coverage report and the "Create YANG Rule" page (ADR-0046).
- `YangRuleExtension` (ADR-0043), and `YangPlatformSetting` and `ModuleAdoption` (ADR-0044).
- The jobs "Verify YANG Tracked Paths" (now part of discovery), "Validate YANG Intended Data" (now part of compliance), "Import YANG Control Pack" (ADR-0046) and "Remediate YANG Drift" (ADR-0045).
- The "Import Benchmark (STIG XCCDF)" job (ADR-0036). It serves whoever curates the control catalog, not the network engineers running compliance, and its draft is only useful with the repository's lab mapping tooling. The XCCDF parser stays in `yang-adapters` (`yang_adapters.benchmark`), where catalog tooling can call it.

The app's remaining job is "Discover YANG Schemas".

Future items. Each needs a user problem the slimmer design cannot solve:

- **Module adoption:** a review status per module (adopted, ignored, needs review) carried forward across versions. It would come back if organizations need to approve which vendor modules rule authors may use, or want same-revision source changes as a review queue. ADR-0029's carry-forward is the starting design.
- **Mixed CLI and YANG rules on one platform:** needs per-rule config types in Golden Config (ADR-0008 item 2), or a dispatcher that writes both a CLI and a JSON backup.
- **Per-rule normalization:** ignored paths, keeping defaults, and a gNMI origin per rule. It is a candidate for Golden Config's pre-compare hook (ADR-0008 item 5).
- **More than one protocol's schema per version:** needed only if operators read different paths over different protocols.
- **Cleanup job:** a Nautobot job, "Clean Up YANG Data", that removes what no compliance rule and no device uses any longer:
    - `path_status` entries for paths no compliance rule on the schema's platform names;
    - schemas for a software version (or device type) that no device runs, only when the user asks for this, because Upgrade Impact compares against an older version's schema;
    - `YangModule` rows that no remaining schema's `modules` refers to.

  Deleting a schema, or rediscovering it with a different module set, leaves its `YangModule` rows today. Discovery uses those rows as the fallback source when a device does not serve a module, so the job keeps a module while any schema refers to it. It must not race a discovery run that has stored a module but not yet saved the schema that refers to it: it skips modules created after the job started, or takes the same lock discovery takes. It supports dry run, reports what it would remove, and logs counts and freed size. Change-log rows are left to Nautobot's Logs Cleanup job (`CHANGELOG_RETENTION`).
- **Drift acceptance in Golden Config:** ADR-0008 item 7.
- **Benchmark import for catalog authors:** turn a STIG XCCDF file (or a licensed CIS export) into a draft catalog, as ADR-0036 did. It would come back as a catalog-author command next to `invoke lab-map-controls`, or in the app if organizations build packs inside Nautobot without the repository.
- **Checking intended configs before commit:** a check in the intended-config repository's CI that reads `YangPath` through the REST API (ADR-0048) and flags a rendered path the target release does not have, before Golden Config renders it. It would come back as an invoke task or script once teams ask for template checks.

**Consequences:** The app has one job, one main model (`YangSchema`, plus stored module sources), the CLI-to-Path Finder and the Software Version YANG tab. Everything else is Golden Config.

---

## ADR-0048: Discovery stores the whole release; paths become rows

**Status:** Accepted. Supersedes ADR-0044's scope and storage rules, and withdraws ADR-0047's "Module adoption" future item.

**Context:** Discovery compiles only the modules that the catalog's paths and the platform's rule paths need (ADR-0044). Everything that searches the schema reads that compiled scope, so a user writing the first rule for a new area cannot find its paths until a rule already uses them:

- the CLI-to-Path Finder's schema search;
- the YANG tab's path browser;
- the rule validator.

A rule saved for a module outside the scope also needs discovery to run again before its backup works.

Measured on the lab's `srl2` (SR Linux 26.7.2) with every module the device serves:

| | Catalog and rule scope | Full inventory |
| --- | --- | --- |
| Modules with sources | 177 | 429 (75 advertised names are not served; none were needed) |
| Source text | — | 7.4 MB raw, 1.06 MB gzip |
| Fetch over NETCONF `get-schema` | — | 62 s |
| Compile, then index | — | 1.4 s, then 0.7 s; no errors; no measurable memory growth |
| Paths (config paths) | 4,633 | 12,700 (4,534) |
| Config paths for BGP / OSPF / ACL | 375 / 0 / 92 | 1,034 / 127 / 278 |

Fetching is the whole cost; compiling and indexing everything is cheap. The gNMI inventory reports no features on SR Linux (it reported 0 for `srl_nokia-features`), so features must come from NETCONF, as discovery already does. A compile with features taken from gNMI fails on `srl_nokia-routing-policy`.

Storage is not a concern at this size. In the dev database on PostgreSQL, two schemas with their scoped sources take about 5 MB. Storing every source adds a few MB per release, less after deduplication: `srl1` and `srl2` share more than half their modules. Even 200 platform and software version pairs stay under a gigabyte. Change-log growth is left to Nautobot (3.3.0 adds pruning options) and is not a design input here.

A Redis cache for sources that no rule uses was considered and rejected. The path index is small enough to store permanently, so caching it adds a miss case and saves nothing. Caching sources would only make a later step instant within the cache window, at the cost of a second storage tier whose expiry users can see.

**Decision:**

- **Discovery stores every source the device serves.** Every served module becomes a `YangModule` row, keyed by `(name, revision, sha256)` as today, so releases share unchanged modules. There is no scope and no adoption step: a Golden Config user thinks in rules and CLI, not in YANG modules, and the rules already say what matters.
- **Discovery skips sources it already has.** A module whose name and revision are already stored is reused without fetching it, so a release that shares most modules with the previous one discovers quickly. A module without a revision is always fetched. The job's **Force** option fetches every source and runs the same-revision conflict check (`conflicting_revisions`). That check is the only way a source changed without a revision bump is found, so Force is how an operator asks for it.
- **The whole release is compiled.** Backups, compliance, plan validation, normalization and Upgrade Impact compile every stored source of the schema with the features NETCONF reports. `scope_paths`, `scope_roots` and the closure walk are removed, and a rule saved for a new area works without discovering again. A module libyang rejects is recorded with its reason and left out; the rest of the schema still compiles (ADR-0044's compile status rules apply). The per-process cache of compiled schemas in `compiled.py` stays, as a documented exception to Nautobot's caching guidance: a libyang context is a C object that cannot be stored in Redis, entries are keyed by `(pk, fingerprint)` so they cannot go stale, and the LRU bound only limits memory. An advertised module the device does not serve and nothing imports is left out and logged, not reported as a missing import: SR Linux advertises 74 `srl_nokia-tools-*` modules (its operational commands) and serves none of them, and leaving them out loses no config path. A missing import still marks the schema `missing_imports`, because libyang rejects the importing module.
- **Config paths become `YangPath` rows.** One row per schema per config node (about 4,500 per SR Linux release) records the keyless path, node kind, leaf type, the defining module, and the node's YANG `description`. State nodes, RPCs, actions and notifications are not stored, because compliance and remediation cannot use them. `YangPath` is a light model on Nautobot's `BaseModel`: no change log, custom fields, tags or notes. Discovery replaces a schema's rows in bulk when its fingerprint changes, so nothing may link to a `YangPath` row; anything a user records lives on Golden Config's rules. It has a read-only list view with filters, a read-only REST API and GraphQL. Rows are deleted with their schema.
- **The path index is read from `YangPath`.** The validator, the path browser and Upgrade Impact query rows instead of an index built from the compiled schema. `schema_index.py` and its hand-built cache key are removed. Which versions have a path is one query: `YangPath.objects.filter(path=...)`.
- **The CLI helper scores in Python (ADR-0049).** It loads one schema's rows (one query) and scores them in Python, so ranking is the same on PostgreSQL and MySQL; database full-text search would be PostgreSQL-only. No cache is added at first. If measurement shows loading is slow, the loaded rows are cached in Django's cache under a key from `construct_cache_key()` that includes the schema fingerprint, following Nautobot's caching guidance.
- **Upgrade Impact compares two schemas' rows.** It reports the rule paths first, then config paths added or removed in modules the platform's rules already use. "Modules the rules use" is derived from the rule paths at report time; nobody maintains it.
- **The YANG tab shows rule status and paths.** The software version's YANG tab shows each rule path with its verified or empty status, then the version's `YangPath` rows with filters. That list is the path browser. The "Modules in scope" table is removed; the schema page keeps the full module inventory.
- **Discovery runs from the software version page.** The app ships a `JobButtonReceiver`, "Discover This Version". It runs the discovery job for the software version the button was clicked on and picks a device the same way the job's **Software versions** input does. The app creates the Job Button for `dcim | software version` itself, from a `nautobot_database_ready` handler connected in its `NautobotAppConfig.ready()`. Nautobot's own handler, connected earlier by the core `extras` app, has created the receiver's `Job` row by then. The app creates the button only when no Job Button for the receiver exists, so an administrator can rename it, change its group or disable it; the signal fires after every `nautobot-server migrate` (including the one `post_upgrade` runs), so a deleted button comes back and the documented way to hide it is to disable it. The receiver job starts disabled, like every Nautobot job, and Nautobot refuses an enabled Job Button for a disabled job, so the button is created disabled while its job is; the getting-started guide's step that enables the app's jobs enables the job, then the button. Discovery never runs automatically when a device's version changes, so devices are only contacted when a user asks.

**Consequences:**

- The CLI helper, the path browser and the validator see every config path the release has, before any rule uses it.
- Discovery of a new release takes about a minute longer on SR Linux, almost all of it fetching sources; later releases fetch only the modules that changed. A release whose fingerprint is unchanged is not fetched again.
- Discovery's scope logic and the "discover again after adding a rule" step go away, so there is less code and one less failure a user can hit.
- The database holds every source and about 4,500 path rows per release. Descriptions are most of each row's size. The cleanup job (ADR-0047) removes sources no schema uses and, on request, schemas for versions no device runs.
- A source changed by the vendor without a revision bump is caught only by a Force run.
- Measured on SR Linux 26.7.2: 4,534 config path rows, the longest path 262 characters, and descriptions about 45% of the row data (1.25 MB of JSON with them, 0.69 MB without). Descriptions are kept.
- Amendment (UAT): `YangPath` is a Nautobot `TreeModel`. Each row's `parent` is the row one path segment shorter in the same schema, set by discovery as it stores the rows. The YANG Paths list opens at the top-level nodes (`max_depth=1`) and expands branches over HTMX like the location tree. The `subtree` filter opens one branch, and any other filter or sort lists full paths. Top-level nodes are module containers, about 31 per SR Linux release.

---

## ADR-0049: The CLI-to-Path Finder becomes a helper for creating rules

**Status:** Accepted. Amends ADR-0046 (rules are created in Golden Config's form).

**Context:** A Golden Config user who wants a YANG rule knows the CLI that configures the setting, not its YANG path. The CLI-to-Path Finder today is a separate tool: it lists candidate paths, and each **Create rule** button opens Golden Config's rule form for that one path. A control usually needs several leaves, such as an SSH timeout and an SSH enable flag, and the finder's schema search sees only the compiled scope (ADR-0044).

Its matching is a keyword search, not a CLI parser:

- reviewed mappings ship only for `nokia_srl`;
- schema search matches the words of the CLI line against node names, so it works for any platform with a discovered schema, but it misses CLIs whose words differ from the YANG names. For example, `ip ssh idle-timeout 300` does not find `ssh-server/config/timeout`, although that leaf's YANG description is "Set the idle timeout in seconds on SSH connections".

**Decision:**

- **Start from Golden Config's rule list.** A `TemplateExtension` on `nautobot_golden_config.compliancerule` adds a list button, **Add YANG Rule from CLI**, to Golden Config's Compliance Rules page. It is shown disabled, with the reason, to users without `add_compliancerule`. The page also stays under **Golden Config > YANG**.
- **One page builds one rule.** The user chooses the platform and the compliance feature, and enters one or more CLI lines. Candidate paths are grouped by CLI line and show their status on each software version. The user ticks the paths the rule should check. **Continue** opens Golden Config's rule form filled in with:
    - the platform and feature;
    - config type JSON and custom compliance on;
    - **Config to Match** with every ticked path, one per line.

  Golden Config's form still saves the rule, and the app's validator still checks it. The app adds no rule-creation code of its own.
- **Search every config path (ADR-0048).** The helper scores the platform's `YangPath` rows on node names and descriptions, with names weighted higher. Paths in modules the platform's rules already use rank first; after that, today's ordering applies: relevance, then verified, then OpenConfig.
- **Improve the matching for every platform:**
    - split hyphenated words in the CLI line, as the path's node names already are;
    - match singular and plural forms (`server` and `servers`);
    - an optional synonym list per network driver in the catalog (for example `idle-timeout` and `timeout`).
- **Reviewed mappings stay per network driver** (`catalog/mappings/<network_driver>.yml`). A new platform, such as Arista EOS, ships its mapping file with its dispatcher.

**Consequences:** A user creates a multi-path YANG rule from CLI they already know, starting from Golden Config's own page, without learning YANG paths first. Golden Config stays the only place rules are saved. Description search finds leaves whose names differ from the CLI words, at the cost of storing descriptions on `YangPath`.

---

## ADR-0050: Minimum Nautobot version is 3.3.0

**Status:** Accepted. Supersedes the Nautobot pin in ADR-0015 and the Nautobot version floor in ADR-0021.

**Context:** ADR-0048 stores every module source a device serves, so discovery creates more `YangModule` rows than before, and each is change-logged. Nautobot 3.3.0 fixes change-log growth and adds options for pruning it. With 3.3.0 as the floor, the app leaves change-log size to Nautobot. Golden Config 3.1.0 and nautobot-plugin-nornir 3.4.0 both require `nautobot>=3.1.0,<4.0.0`, so neither blocks the change, and the lock file already resolves Nautobot 3.3.0.

**Decision:** The app requires Nautobot `>=3.3.0,<4.0.0`. The floor is set in `pyproject.toml`, `tasks.py`, `invoke.example.yml`, `invoke.mysql.yml`, `development/Dockerfile`, the CI test matrices and the docs.

**Consequences:** Installs on Nautobot 3.2.x must upgrade Nautobot before installing the app. The app does not trim what it writes to the change log.

---

## ADR-0051: Discovery reads every standard module inventory

**Status:** Accepted. Widens ADR-0013 for discovery only; compliance, remediation, the catalog and the lab stay SR Linux only.

**Context:** Discovery read the module inventory only from the RFC 8525 `/yang-library`, which SR Linux serves. A test against two non-lab devices showed that is not enough:

- Arista EOS answered NETCONF on 830 but implements neither form of `ietf-yang-library`; its 251 modules are listed in the `<hello>` capabilities (RFC 6020 and RFC 7950 section 5.6.4).
- Community SONiC answered RESTCONF on 443 with the RFC 7895 `/modules-state` only, in JSON whatever was asked, with a `schema` URL per module and submodule on the device.
- Arista ships `openconfig-bgp-neighbor` with a `\u` escape on a continuation line of a multi-line description; libyang rejects it, which took down every module importing BGP.

**Decision:**

- NETCONF reads `/yang-library`, then `/modules-state`, then the `<hello>` module capabilities, using the first the server gives. SR Linux still answers the first.
- RESTCONF reads `/yang-library`, then `/modules-state` when the server answers 400 or 404. A JSON reply is converted to the equivalent XML, so one parser reads either encoding.
- RESTCONF serves module sources from the URL the library gives (`location` in RFC 8525, `schema` in RFC 7895), only when it is https on the device itself, so the device credentials go to no other host. Other URLs, such as SR Linux's `file:///` locations, are ignored.
- Compiling keeps the backslash of an unknown escape in a double-quoted string, on the line libyang names, as YANG 1.0 tools read it. It is reported in the compile log as a warning, like ADR-0048's rewritten deviation default. Stored sources are not changed.
- When a `not-supported` deviation removes the node a leafref points to, compiling drops that one deviation statement, in memory and with a warning, and keeps the leafref's module and the deviation module's other deviations. libyang names only the missing node and the leafref, so the deviation dropped is one whose target ends in that node, at the top level or under the leafref's top-level node, sharing the longest path with the leafref. Leaving out the module holding the leafref instead was measured on EOS and lost `openconfig-system`, `openconfig-network-instance` and `openconfig-platform`.
- A module left out that fails again, because another module still loads it, takes the modules importing it, directly or through others, out with it.
- Import and include arguments may be quoted (`import "openconfig-macsec" {`), as Arista writes them.
- A stored source of the same name and revision is reused without fetching only when a schema of the same platform uses it. Vendors change modules such as OpenConfig's without changing their revision, so another platform's copy is fetched again.
- Ports stay the adapters' defaults (gNMI 57400, NETCONF 830, RESTCONF 443). A per-protocol port setting is a future item; SONiC's gNMI on 8080 is not reached until then.

**Consequences:**

- On the test devices, SONiC discovered over RESTCONF: 87 modules, 90 sources with the submodules, 1,010 config paths, compile ok. EOS discovered over NETCONF: 251 modules and 251 sources, 2,708 config paths. 21 not-supported deviations of leafref targets were dropped and one escape kept, all listed in the compile log. Two Arista modules are left out because they augment nodes EOS's own modules do not have (`arista-system-augments`, `arista-bgp-deviations`), so the schema's status is `partial`: a schema that compiled with modules left out is partial, and `error` now means nothing compiled.
- A vendor's not-supported marking is lost for the nodes whose deviation is dropped; a rule on such a node passes validation although the device does not support it.
- The inventory forms and the source URLs are covered by unit tests with RFC-form replies; there is no lab for EOS or SONiC (ADR-0013).
