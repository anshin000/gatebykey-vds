# Two requests, one call left

Can a second request reach the provider while the first is still waiting for a reply?
This test starts two signed chat requests together against the same account with
`max_calls=1`. Both have the same input but different request IDs. Exactly one
should reach the mock provider.

## Run it locally

Use Python 3.12+ in a fresh development environment. The checkout and package
install need internet access. The test itself runs offline with synthetic data,
a temporary SQLite journal and a mock provider. No API key, account, MCP client
or server is required.

```sh
git clone https://github.com/anshin000/gatebykey-vds.git
cd gatebykey-vds
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r gate_connector/requirements-selfhost.txt
python -B -m unittest discover -s tests -p test_controls.py -k test_two_requests_for_last_slot -v
```

From an existing checkout with dependencies installed, run just the last command
from the repository root. Expect `Ran 1 test` and `OK`. If you see `Ran 0 tests`,
check that your checkout includes [the test](../../tests/test_controls.py#L125-L165).

## How to force the overlap

1. Two workers and the test thread meet at a `threading.Barrier`. Either worker can win.
2. The first call to the mock signals `entered` and waits for `release`.
3. While the mock is paused, the test waits for the other worker to finish and
   verifies its signed response. It also checks the reservation in the journal.
4. The test releases the mock in a `finally` block, then verifies the winning
   response, the final journal entry and the total mock call count.

| Checkpoint | Request that reached the mock | Other request | Journal |
| --- | --- | --- | --- |
| Mock paused | Waiting for reply | `quota_exhausted` | One row for the winner, `unknown` |
| Mock released | `completed` | Already finished | Same row, `completed` |

The timeouts bound the wait if something breaks. No sleeps determine the order.
The important check happens **before** the mock replies. A final count of one
alone could also come from two requests that ran in sequence.

This exercises the [connector](../../gate_connector/node.py) and its
[quota accounting](../../gate_connector/executor.py) in one process with a shared
journal. It does not measure a hosted relay, a live provider or multiple nodes.

## Compare with your own workload

If you see bursts in a real app, try the same overlap in a local test with your
usual concurrency and synthetic inputs. Keep the one-call limit and use distinct
IDs. How many calls reached the mock? A count is enough for feedback. Keep
credentials, payloads, identifiers and logs private.
