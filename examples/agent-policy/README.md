# One allowed call, three decisions

Run a real MCP tool over local stdio using only the open-source GateByKey VDS checkout. The tool selects a predefined test case. The node verifies a signed request and enforces the model and call limit. A mock counts how often the provider would have been called.

## Run locally

Copy the `examples/agent-policy` folder into your reviewed [GateByKey VDS checkout](https://github.com/anshin000/gatebykey-vds/tree/43d14a5da5a610d8518760a8bd3856ff490d15c7) if you have the example separately. From the repository root, use a fresh development environment with Python 3.12. Keep these optional packages off your VDS.

```sh
python3 -m venv .demo
. .demo/bin/activate
python -m pip install -r gate_connector/requirements-selfhost.txt "mcp==1.30.0"
python -IB examples/agent-policy/policy_demo.py
```

For the LangChain tool adapter, use the same environment.

```sh
python -m pip install "langchain-mcp-adapters==0.3.2" "langchain-core==1.9.8"
python -IB examples/agent-policy/policy_demo.py --client langchain
```

| Request | Expected result | Cumulative simulated provider calls |
| --- | --- | ---: |
| Model outside the allowed list | `denied` | 0 |
| Approved model | `completed` | 1 |
| New request for the approved model | `quota_exhausted` | 1 |

A fresh test journal is created on each run. The two approved calls have distinct IDs. The second call exercises the quota, independent of duplicate detection.

These requests run in sequence. To try the same limit with two concurrent requests, run the [last-slot race test](../quota-race/README.md).

## What this demonstrates

The MCP client discovers one tool with one argument, `scenario`. The client and the local tool use the MCP protocol. The tool delegates to the project's synthetic fixture in `tests/test_controls.py` and the node in `gate_connector/node.py`. The fixture blocks outbound socket connections and replaces the provider call. The program checks the signed response, the exact number of mock calls, and the absence of three known plaintext markers in the fixture packets.

The demo has no model inference, real provider, hosted relay, payment, account or application SDK. The client calls the tool deterministically. This does not test a model's choice of tools. Test identities share a process and are discarded. Never give the demo real credentials or use it as a production service.
