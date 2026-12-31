# GateByKey compatibility check on ClawHub

The suggested listing slug is `gatebykey-check`. This skill reports whether a stopped Python text-chat project fits the GateByKey offline planner. It needs Git, Python 3.12+ and a reviewed checkout of [GateByKey VDS](https://github.com/anshin000/gatebykey-vds). Its source is [skills/gatebykey-check](../../skills/gatebykey-check/SKILL.md).

Try “Can I connect this Python app to GateByKey without moving its API key?” The report includes the checked revision and the planner status, plus file and call counts where available. If the planner requires review, the report includes its reason.

Run the preview from the repository root with the [official ClawHub CLI](https://docs.openclaw.ai/clawhub/quickstart). The package contains only the skill’s `SKILL.md`.

```sh
clawhub -V
clawhub skill publish ./skills/gatebykey-check --dry-run
```

The maintainer can sign in with `clawhub login` if prompted. After reviewing the preview, omit `--dry-run` to publish under the maintainer account. Check the published version and source with `clawhub inspect @PUBLISHER/gatebykey-check --version 1.0.0 --json`, replacing `PUBLISHER` with the listing owner.

## Verification

ClawHub CLI 0.28.3 resolved this single-file package as `gatebykey-check@1.0.0` in a dry run.

OpenClaw 2026.12.15 loaded the workspace skill in two fresh profiles on Linux. It listed the skill as eligible and user-invocable. A loopback model fixture opened the skill and invoked the plan through OpenClaw’s exec tool. The fixed-model app returned `supported` with one file and one call. The streaming app returned `review_required` with `unsupported_chat_or_key_use`. SHA-256 snapshots of both application trees, including synthetic `.env` files, matched before and after the runs. The test did not require a live model, provider credentials or GateByKey registration.
