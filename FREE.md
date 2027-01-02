# GateByKey Free · one prompt on your own VDS

Use this path for a Python application that calls OpenAI text chat with one literal model. Your application signs and encrypts jobs. GateByKey registers the app, routes jobs and returns encrypted results. Only the VDS opens the job and calls OpenAI. No provider key or sealed provider key goes through GateByKey Free. The relay sees routing metadata, source addresses, job sizes, timing and status. Model charges and server costs remain yours.

## Prompts for Claude Code or another coding agent

Choose a prompt in [English](PROMPTS.md#en), [Russian](PROMPTS.md#ru) or [Spanish](PROMPTS.md#es) and run it from your stopped development checkout.

| Your situation | English | Русский | OpenAI calls during setup |
| --- | --- | --- | --- |
| Key already on a separate server | [Use SSH](PROMPTS.md#key-on-your-vds) | [Ключ на VDS](PROMPTS.md#ключ-уже-на-vds) | 0 |
| Key still in the project's `.env` | [Move the key](PROMPTS.md#move-a-key-from-env) | [Перенести ключ](PROMPTS.md#перенос-ключа-из-env) | 1 potentially billable probe |
| App and connector share one OS user | [Install locally](PROMPTS.md#app-and-connector-on-the-same-vds) | [Один VDS](PROMPTS.md#приложение-и-коннектор-на-одном-vds) | 0 |
| Unsure whether the code is supported | [Check offline](PROMPTS.md#check-compatibility-offline) | [Проверить код](PROMPTS.md#проверка-совместимости-офлайн) | 0 |
| App already registered | [Check connectivity](PROMPTS.md#check-an-existing-connection) | [Проверить связь](PROMPTS.md#проверка-действующего-подключения) | 0 |

A machine registration is scoped to one application path, OS account and public egress IP. It has no password, browser login, billing or operator approval. Normal tool permissions still apply. The agent needs a trusted SSH connection and a source of credentials under your control. It cannot create a provider account or buy a VDS for you.

## Before the agent runs

- Use Linux with Git, OpenSSH and Python 3.12+ with PyNaCl in the application's runtime environment. Run the CLI with that Python. Keep a safe recovery point for the source code and a way to rotate the key. Unset inherited OpenAI credentials, endpoint overrides and old GBK runtime settings. Do not use a custom gateway, Azure endpoint, API Gate token or other provider.
- The VDS needs outbound HTTPS, working time synchronization, systemd, a non-root SSH user with lingering enabled and PyNaCl for `/usr/bin/python3`. Use a separate OS account dedicated to this connector. Verify its SSH host key independently and configure key-based login. Do not disable SSH host checks.
- For a fresh Debian 13 VDS, an authorized administrator can run the following as the connector user with sudo access. The agent may do so only if explicitly authorized to install these packages and enable the persistent user service. Replace the alias in every command. This requires no additional inbound port.

```bash
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes my-vds 'sudo -n apt-get update && sudo -n apt-get install -y python3-nacl ca-certificates dbus-user-session && sudo -n loginctl enable-linger "$(id -un)"'
```

- For a key already on the VDS, the owner supplies a private regular file `~/.gatebykey/import/openai.key` on the VDS. Its parent directories under the home must be mode 0700, the file 0600. It contains only the dedicated OpenAI key. Do not paste it in chat or shell arguments. The CLI leaves this owner-managed input on the VDS. The installed service uses its own sealed copy. Remove the original when no longer needed. Root and the node user can access the key.
- Only for migration, the project root must instead have a private, untracked, single-link `.env` with exactly one plain `OPENAI_API_KEY` assignment. No shell interpolation. The CLI reads this local source and seals the value for the VDS, which receives it over SSH stdin. The app host already has the source secret in this mode. Removing a line cannot erase backups, logs, history or old processes. Review other copies and rotate exposed keys.

## Agent procedure

1. Use the specified project directory. Clone the supplied public repository outside the project. Verify the requested revision if any. Record the commit and inspect the tools. Never display project credentials, app output, SSH private keys or binding state. Do not run project code, modify shell profiles, commit or deploy.

```bash
gbk=$(mktemp -d)
git clone --branch v0.3.0-rc.3 --depth 1 https://github.com/anshin000/gatebykey-vds.git "$gbk"
git -C "$gbk" rev-parse HEAD
```

- **Existing connection check only.** Use the original app user and directory. Skip directly to step 4. Never register or reinstall to repair a failed check.
- **Offline plan only.** Follow the plan step in [CLAUDE.md](CLAUDE.md). Stop after reporting the result.

2. Check prerequisites and perform the offline plan. Stop for unsupported code. Do not use offline apply, the rental commands or a separate enrollment. Use a clean project with the same user and egress IP that will run it. For an explicit same-user installation on this VDS, run the preflight checks locally, skip SSH and select `--here` in step 3.

```bash
python3 -IB -c 'import nacl, sys; assert sys.version_info >= (3, 12)'
ssh -T -a -x -o BatchMode=yes -o StrictHostKeyChecking=yes my-vds '/usr/bin/python3 -IB -c "import nacl" && systemctl --user is-active default.target && test -f "/var/lib/systemd/linger/$(id -un)"'
python3 -ISB "$gbk/integrate.py" --project .
```

3. Run **only the authorized command** from the app root. With the key already on the VDS the default makes zero model calls. Append `--probe` only with express permission for one potentially billable test.

```bash
python3 -IB "$gbk/free.py" register --vds my-vds
```

For an optional USD limit on a **new** binding, append `--usd-budget /absolute/path/to/limits.json` to the authorized registration command. Use the [budget file format and pricing rules](OPERATIONS.md#usd-budgets). Use only owner-approved rates and caps for the exact model. If the file fails validation, stop. Do not retry without the budget. A probe also draws from the budget. Passing this flag cannot update an existing binding.

For the explicitly authorized migration prompt only, use this instead. A failed probe leaves the application and source credential in place. Never retry a failed or uncertain provider call automatically.

```bash
python3 -IB "$gbk/free.py" register --vds my-vds --from-dotenv --move --probe
```

If the project already runs on the owner's VDS and the owner explicitly requests same-user installation, substitute `--here` for `--vds my-vds`. In this mode the application account can also read the connector files. For isolation use separate users.

4. Verify the binding, signed node response, running service and recent relay contact. Check never invokes the model.

```bash
python3 -IB "$gbk/free.py" check
```

Report the revision, state, number of changed files and whether a probe actually passed. A connectivity check cannot establish provider validity. Rerunning register for an existing binding verifies it without another probe. Stop on nonzero exit. If setup is interrupted, review the state with the owner before revoking. Never print raw logs or run commands that read the private files.

## Limits and removal

A lost preparation response leaves a recovery record under your private GateByKey home. Use the same user, project and VDS to retry revocation. Cleanup without a verified node identity applies only to a matching uninstalled node with no service or active grant. If cleanup is unconfirmed, check the VDS before retrying. A revocation report with `owner_files_removed: false` means the tool leaves owner-managed import files and project secrets alone. Review your own copies and rotate credentials separately.

Defaults are 1,000 calls over the life of the binding and 1,024 completion tokens per call. Set `--max-calls` and `--max-tokens` at registration. A probe consumes a call. The VDS pins the application signer, model, limits and OpenAI endpoint. Set spending limits at the provider too. The systemd user service polls over HTTPS, including after logout and restart. The app stores a limited GateByKey grant and signer in `~/.gatebykey/apps`. Only the adapter and binding ID go into the project. Protect the SSH account and local application state. An agent with unrestricted shell or SSH access can read files its user can access.

To disconnect, run the following **only at the owner's request** from the same directory and account while SSH is available.

```bash
python3 -IB "$gbk/free.py" revoke
```

Revocation disables the relay grant, stops and removes the bound service and clears the local binding. It does not revoke the provider key, erase owner-managed import files or restore previous code or credentials. Restore code from version control if needed. If local state or SSH access is lost, stop the dedicated service and rotate the key at the provider.
