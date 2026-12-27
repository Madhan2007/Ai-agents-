# Testing plan (pending)

Use fakes by default; no live credentials or meter usage in normal CI. Cover route precedence, quota reservation/concurrency, 429 cooldown, failover, unknown effect reconciliation, denial, cancellation, recovery, voice fallback and data redaction. Record actual test results and hardware-specific opt-in benchmarks. No runtime tests exist yet.
