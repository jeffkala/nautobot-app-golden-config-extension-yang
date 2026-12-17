# Drift Acceptance

A non-compliant Golden Config compliance result accepted as a documented exception. It works for every rule type (CLI, JSON, XML and YANG). Create one from the **Accept Drift** button on a compliance result, or from **Golden Config > YANG > Drift Acceptances**.

An acceptance covers the drift exactly as it was when accepted. Its status is computed on every read:

- `active`: The result still has the accepted drift and the acceptance has not expired. Only active acceptances count a result as accepted drift.
- `expired`: The expiry date has passed.
- `changed`: The result's missing or extra configuration differs from what was accepted.
- `resolved`: The result is compliant now.

The **Drift Report** (**Golden Config > YANG > Drift Report**) counts compliant results, accepted drift and unaccepted drift separately.

- `config_compliance` (Config Compliance): The Golden Config result. It must be non-compliant when the acceptance is created, and it cannot change afterwards: the accepted drift belongs to that result.
- `accepted_by` (User): The user who created the acceptance. Set automatically.
- `reason` (text): Why the drift is accepted, for example a change ticket or a risk decision.
- `expires` (date): The last day the acceptance covers. Must be after today when created.
- `accepted_missing` (JSON): The result's missing configuration when accepted. Set automatically.
- `accepted_extra` (JSON): The result's extra configuration when accepted. Set automatically.
