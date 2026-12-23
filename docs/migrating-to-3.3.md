# `policy_name` on `guardrails.decide()`: the 3.3 plan was dropped

An earlier version of this page said that omitting `policy_name` would become
a `ValidationError` in 3.3. **That change was never made and will not be.** You
don't need to change any code because of it.

## What happens now

| You call `decide()` with | The SDK sends | Policy used |
| --- | --- | --- |
| no `policy_name` (or `None`) | nothing | the one the server picks: your primary policy (see the note below) |
| `policy_name="my-policy"` | `my-policy` | `my-policy` |
| `policy_name="default"` | `default` | the policy named `default` |
| `policy_name=""` | nothing is sent | none: `ValidationError` |

**Note:** for some organizations the server still picks the policy named
`default` when the name is left out. Their decisions don't change.

## What changed

Older versions sent `"default"` when you left the name out, and since 3.2.2
also raised a `DeprecationWarning`. If your primary policy has another name,
that evaluated the wrong policy, or denied the call because no policy is named
`default`. The SDK now leaves the field out, as the Node SDK does.

## Do I need to do anything?

- **You already pass `policy_name`:** no. It is sent as given.
- **You leave it out:** check that your primary policy is the one you want
  enforced. To keep evaluating the policy named `default`, pass
  `policy_name="default"`.
- **You silenced or filtered the `DeprecationWarning`:** you can remove that
  filter.
