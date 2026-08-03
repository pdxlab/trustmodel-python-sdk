# Migrating from `trustmodel<=3.2.x` to `trustmodel>=3.3.0`

The 3.3 release makes one previously-implicit contract explicit. If
your existing code passes an explicit `policy_name=` today (or you've
already run 3.2.2 in staging without seeing `DeprecationWarning`
noise), you don't need to change anything for 3.3.

## What breaks in 3.3

**`client.guardrails.decide()` no longer defaults `policy_name` to
`"default"`.** Omitting the kwarg is a `ValidationError` at request
time.

Before (3.2.x — deprecated, still works with a warning):

```python
decision = client.guardrails.decide(
    tool="email.send",
    args={"to": "user@example.com"},
    agent_id="my-agent",
    # policy_name omitted → silently used the org's "default" policy
)
```

After (3.3+):

```python
decision = client.guardrails.decide(
    tool="email.send",
    args={"to": "user@example.com"},
    agent_id="my-agent",
    policy_name="my-policy",  # or "default" if you really want the fallback
)
```

## Why

The previous default routed uncovered actions through whatever the
org's `"default"` policy said. Historically that policy allowed all
tools — a customer who forgot the `policy_name=` kwarg got silent
allow-all on every call with green verdicts that looked correct.

TRUS-1556 P2 flips the aurora-side `default` policy to
`default_action: deny` so uncovered actions fail closed. But relying
on that fix alone means every SDK caller becomes silently gated by
the deny policy — which is safer, but the failure mode is worse
("everything I do gets denied") than a clear error at the call site.

Requiring an explicit `policy_name` moves the decision back to the
caller, where it belongs.

## Migration steps

1. **Upgrade to 3.2.2.** Run your test suite with
   `PYTHONWARNINGS=default::DeprecationWarning`. Every `decide()`
   call that omits `policy_name` will emit
   ```
   DeprecationWarning: guardrails.decide(): omitting policy_name is
     deprecated and will be a hard error in trustmodel 3.3.
   ```
   Fix each call site.

2. **Pin `trustmodel>=3.2.2,<3.3` in production** while you migrate.

3. **When every call site is fixed**, bump to `trustmodel>=3.3.0`. The
   SDK now raises `ValidationError` at the call site if `policy_name`
   is missing.

## Non-breaking changes in 3.3

The `trustmodel-python-sdk` semver contract only guarantees
back-compat for `client.*` public methods and the `Decision` /
`Framework` dataclasses. Internal helpers (anything starting with
`_`, and the `endpoints._runtime_transport` module) may change in
minor releases without a deprecation warning.

## What if I actually want the fallback?

Pass `policy_name="default"` explicitly. That's fine — the SDK
respects it and Aurora resolves whatever policy your org has
published under that name. The change in 3.3 is purely that the
choice has to be visible in the source code.
