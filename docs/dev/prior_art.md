# Prior Art

The research behind the must-haves (MH-1 to MH-9) and should-haves in the project specification. Decisions that follow from it are recorded in the [Architecture Decision Records](arch_decision.md), mainly ADR-0011, ADR-0019 and ADR-0020.

## RFC 9968: Operator Problems

[RFC 9968](https://www.rfc-editor.org/rfc/rfc9968) reports on the IAB workshop on the Next Era of Network Management Operations (NEMOPS, May 2026). The operator problems it records map to the app's must-haves:

| Problem reported by operators | Must-have |
| ----------------------------- | --------- |
| Tools must be easy to use and "just work"; a lack of open-source tools blocks adoption. | MH-1 |
| Network engineers are usually not developers; in-house tools take years. | MH-2 |
| NETCONF/YANG coverage is incomplete, so CLI scraping is still necessary. | MH-3 |
| Engineers who know the CLI cannot find the matching YANG leaves. | MH-4 |
| Vendor YANG diverges from the CLI; vendor-specific knobs do not map to standard models. | MH-5 |
| OpenConfig models lack feature richness and stability for some operators. | MH-6 |
| Model and API changes between releases break automation. | MH-7 |
| Debate fatigue over which protocol and model to use. | MH-8 |
| Off-box translation adapters, open-source reference implementations, interop testing and client libraries are recommended. | MH-9 |

## Existing Tools

### Commercial Platforms

- **Cisco NSO** and **Nokia EDA** show that model-driven compliance and remediation work at scale, but they are paid and centred on their vendors. EDA lets operators accept or reject detected deviations, which inspired drift acceptance (SH-1).
- **NetBox Labs gNMI discovery** captures a device's configuration as OpenConfig JSON. It covers discovery, not compliance or remediation.

### Open-Source Building Blocks

- **libyang** (CESNET) compiles schemas at runtime, applies features and deviations, parses XML and JSON, validates, and prints RFC 7951 JSON. It is the schema and normalization engine (ADR-0002, ADR-0016).
- **ncdiff** (Cisco, Apache-2.0) computes NETCONF edit-config diffs. It is XML-only, compiles YANG with pyang, and has had no gNMI or RESTCONF output since 2018, so it is a design reference for Phase 3, not a dependency (ADR-0019).
- **OpenConfig featureprofiles** (Apache-2.0) groups OpenConfig paths per feature in test READMEs and records per-vendor deviations. It seeds the control catalog in Phase 1.5 (ADR-0020, SH-2).
- **Pydantify** generates Pydantic classes from YANG. It needs code generation per schema and does not parse XML, so it is at most a developer aid (ADR-0002).

### Lessons

- **Cisco YDK** generated an SDK per model and was archived when maintenance stopped. This project loads schemas at runtime (ADR-0002), keeps dependencies few, and follows the standard Nautobot app template so it stays maintainable.

## The Gap This App Fills

An open-source, multi-vendor, model-driven compliance tool inside the source of truth. It reuses Golden Config and treats native and OpenConfig models equally.
