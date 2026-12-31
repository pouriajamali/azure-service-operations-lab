# Upgrade to the local rollback preview

Extract the [v0.2.0-preview.1 source](https://github.com/pouriajamali/azure-service-operations-lab/releases/tag/v0.2.0-preview.1)
into a fresh directory. Run these commands from that directory with the .NET 10
SDK and Python 3.10 or later. Keep the previous preview in a separate directory.

```sh
python scripts/rollback.py > rollback.json
python scripts/rollback.py --healthy > control.json
python tests/test_rollback.py
```

The two JSON filenames are examples. Redirection replaces existing output.
The previous HTTP harness and mocked traffic checks still run from the
[repository root](../README.md#additional-local-checks). The API's `/version`
response adds a `build` string. Update strict response parsers and any checks
that pin the former `version`. No data migration or cloud operation is needed.

## Reading the evidence

The [client](../scripts/rollback.py) publishes two builds from the same
source with build identifiers `0.2.0-preview.1+v1` and `0.2.0-preview.1+v2`.
Both run concurrently on loopback ports chosen by the OS. These are local
revision labels within this release. They do not refer to previous Git tags.

1. Before directing reads to a process, the client checks its build and
   revision via `/version` and requires HTTP 200 from `/health/ready`.
   The `probes` array records which request follows each successful check.
2. Each row in `requests` records a read in order. The client matches its
   `correlationId`, status and route against that process's structured log
   before setting `logMatched`. The random identifiers vary between runs.
   Probe traffic is excluded from the six reads.
3. Request 4 asks v2 to delay work for 1,000 ms. Its 100 ms cooperative budget
   expires. The client requires the service's timeout response and checks v1
   again before sending request 5. Request 4 stays failed and is never retried.
   Look for two v1 successes after the v2 timeout and `finalRevision` of `v1`.
4. In the healthy control, request 4 has no delay and the final revision is
   `v2`. The client switches back only on an observed candidate timeout.

The script stops on identity mismatch, a failed probe, a missing log match,
an unexpected response or a different sequence. It closes both processes and
discards temporary publish directories and logs. Preserve stdout from a
successful run if you need the report.

The test models a single client's routing rule. It does not measure Azure
traffic weights, failure propagation across clients, image rollout, persistent
faults, secret delivery or recovery of writes. A readiness response only
checks local configuration. See [evidence boundaries](EVIDENCE.md).
