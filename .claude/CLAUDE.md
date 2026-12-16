# CLAUDE.md — working on nautobot-app-golden-config-extension-yang and yang-adapters

## Read first
1. `SPEC.md` — scope, data models, phases, acceptance criteria. Section 15 lists the must-haves (MH-1 to MH-9) from RFC 9968; every phase must pass its must-have acceptance tests. Background in `docs/dev/prior_art.md`.
2. ADRs — in the app repo they live in `docs/dev/arch_decision.md` (the template's location). Follow them; if you need to deviate, add a new ADR that supersedes the old one instead of silently changing direction.
3. NTC Nautobot skills — before writing any app code, review the available NTC skills for Nautobot and follow their best practices. Scaffold the app with the `ntc-claude` skill. Record which skills were used here:
   - Skills used: `ntc-new-app` from the `ntc-claude` plugin (app scaffold from `nautobot/cookiecutter-nautobot-app`, template type `app`). NTC rules applied throughout: python-style, documentation, security, docker-development, reviewer-standards, scope-and-simplicity, code-comments, apps/nautobot-app-golden-config.

## Repository layout
Single repo (ADR-0012). The repo root is the Nautobot app, in the cookiecutter template layout.
- `nautobot_golden_config_extension_yang/` — the Nautobot app package (min Nautobot 3.2.11), created with the `ntc-claude` skill. Depends on `yang-adapters`, `nautobot-golden-config`, `nautobot-plugin-nornir`.
- `yang-adapters/` — plain Python library subfolder with its own `pyproject.toml` (no Django imports, ever), installed into the app as a Poetry path dependency. Protocol adapters, discovery, libyang schema/normalization, path translation, diff.
- `lab/` — SR Linux containerlab topology (`topology.clab.yml`, 2 nodes, SR Linux tags pinned there as defaults; optional gitignored `lab/.env` overrides them, ADR-0022), startup configs.
- `development/docker-compose.clab.yml` — compose add-on that runs containerlab as a container.

## Commands
- App dev stack: `invoke build`, `invoke start`, `invoke tests` (from the generated tasks.py)
- App tests: `invoke unittest` / `invoke tests` (Django `unittest` via `nautobot-server test`, per the template)
- Library tests: `invoke unittest-adapters` (runs `python -m unittest discover` for `yang-adapters/` in the dev container); lint the library with `invoke pylint --target yang-adapters/yang_adapters --recursive`
- Lab: `invoke lab-up` / `invoke lab-down [--keep-objects]` / `invoke lab-status` (SPEC 14.2). Needs `NAUTOBOT_YANG_LAB_USERNAME`/`NAUTOBOT_YANG_LAB_PASSWORD` in `development/creds.env`. Lab nodes: `srl1` 172.24.24.11 (previous tag), `srl2` 172.24.24.12 (current tag).
- Integration tests: `invoke integration-tests` (brings up the SR Linux lab, runs the `tests/integration/` suites with `GC_EXTENSION_YANG_LAB=1`, tears down unless `--keep-lab`)

## How to work (SPEC 16)
- One phase per session; one PR to `develop`; report every acceptance criterion and must-have with evidence; then stop for review.
- If something is missing or conflicts, stop and ask in the PR description instead of guessing on anything irreversible.
- v1 targets SR Linux only (ADR-0013). Intent comes from GC's existing GraphQL + Jinja pipeline (ADR-0014).

## Template alignment (SPEC 14.0)
- The public `nautobot/cookiecutter-nautobot-app` template (`nautobot-app/`) is the source of truth for repo layout, `tasks.py`, Docker Compose files, `pyproject.toml` tooling, mkdocs docs, towncrier, and CI workflows. If `ntc-claude` output differs, the template wins unless an ADR says otherwise.
- After scaffolding, bake the template with the same inputs and diff. Remove unintended differences; document intended ones in `docs/dev/arch_decision.md`.
- Never rename or remove template invoke tasks. Add new tasks (lab tasks) in the same style.
- New compose files are opt-in via `compose_files` in `invoke.yml`; don't change the default list.
- Every PR adds a towncrier fragment in `changes/`. Docs changes go in the template's mkdocs nav sections; `invoke build-and-check-docs` must pass.

## Conventions
- Python 3.11+ and Nautobot 3.2.11+ minimums; type hints everywhere; linting per the generated project config.
- All device I/O goes through the `Adapter` protocol in `yang-adapters`. The Nautobot app never imports `pygnmi` or `ncclient` directly.
- All structured data is normalized to RFC 7951 JSON via libyang before comparison or storage.
- Credentials come from Nautobot Secrets Groups via nautobot-plugin-nornir. Never hard-code or log secrets.
- Golden Config is a hard dependency (ADR-0009). Before building anything, check whether GC already provides it (SPEC 9.1) and reuse it. Only YANG-specific code belongs here (SPEC 9.2). If something generic is missing from GC, note it as an upstream candidate (ADR-0008) and do not build a parallel version.
- Extend Golden Config through its supported hooks (custom compliance, custom remediation, custom dispatcher, one-to-one extension models). Do not fork or monkeypatch GC.
- Before writing GC integration code, read the installed GC source for the exact function signatures and storage locations, and record what you found in an ADR.

## Guardrails
- Phases 0–2 are read-only toward devices. No code path may call `set_config` with `dry_run=False` until Phase 3, and then only behind a Nautobot job with approval required.
- Tests never touch non-lab devices. Integration tests use only the SR Linux containerlab topology and are skipped in the default unit test run (app: Django tests in `tests/integration/` gated by `GC_EXTENSION_YANG_LAB=1`, following the template's `nautobot-server test` runner; library: same gating with `@unittest.skipUnless`).
- Use `unittest`, never pytest. In the app, use Nautobot's testing helpers (`nautobot.core.testing`: API, view, filter-set, model test cases) and Django `TestCase`. Do not add pytest, pytest-django, or pytest plugins to either package.
- CI must never require licensed images. SR Linux is the only lab platform in v1.
- Every normalization rule gets a golden test (same config in XML and JSON_IETF -> identical output).

## Definition of done for any change
- Tests added/updated and passing.
- Migrations included for model changes.
- SPEC acceptance criteria for the phase are checked off or updated, including the must-haves (SPEC 15.1) that apply to that phase.
- No workflow added that requires users to write Python or YANG (MH-2).
- New decisions captured as an ADR.
