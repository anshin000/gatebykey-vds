# GateByKey compatibility check on ClawHub

The suggested listing slug is `gatebykey-check`. This skill reports whether a stopped Python text-chat project fits the GateByKey offline planner. It needs Git, Python 3.12+ and a reviewed checkout of [GateByKey VDS](https://github.com/anshin000/gatebykey-vds). Its source is [skills/gatebykey-check](../../skills/gatebykey-check/SKILL.md).

Try “Can I connect this Python app to GateByKey without moving its API key?” The report includes the checked revision and the planner status, plus file and call counts where available. If the planner requires review, the report includes its reason.

Run the preview from the repository root with the [official ClawHub CLI](https://docs.openclaw.ai/clawhub/quickstart). The package contains only the skill’s `SKILL.md`.

```sh
clawhub -V
clawhub skill publish ./skills/gatebykey-check --dry-run
```

The maintainer can sign in with `clawhub login` if prompted. After reviewing the preview, omit `--dry-run` to publish under the maintainer account. Check the listing's version and source with `clawhub skill inspect gatebykey-check`.
