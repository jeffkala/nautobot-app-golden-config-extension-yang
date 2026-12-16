# Extending the App

Extending the application is welcome, however it is best to open an issue first, to ensure that a PR would be accepted and makes sense in terms of features and design.

Generic Golden Config improvements (path matching for JSON rules, per-rule config types, a pre-compare normalization hook) belong upstream in Golden Config, not in this app; see ADR-0008 in the [Architecture Decision Records](arch_decision.md). Device protocol support is extended by implementing the `Adapter` protocol in `yang-adapters`.
