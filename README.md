# Azure Service Operations Lab

[Local rollback · v0.2.0-preview.1](https://github.com/pouriajamali/azure-service-operations-lab/releases/tag/v0.2.0-preview.1) · Author and maintainer [Pouria Jamali](https://github.com/pouriajamali) · [MIT](LICENSE) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

**Which revision served the first read after a timeout?** This offline lab lets
.NET developers trace six HTTP requests across two local ASP.NET Core processes.
The client switches to a candidate revision, observes a 504, then checks the
original revision before sending the next read. Each row in the JSON report
matches a request in the serving process's log.

## Quickstart

From the extracted source root, use the .NET 10 SDK and Python 3.10+.
The scripts use the standard library and the SDK's local framework packs.
No cloud login, Docker, external NuGet feed or Python packages are required.

```sh
python scripts/rollback.py
python scripts/rollback.py --healthy
```

### Request sequence with the delayed read

```mermaid
sequenceDiagram
    participant C as Local client
    participant A as v1
    participant B as v2
    C->>A: Check build and readiness
    C->>A: Reads 1 and 2
    A-->>C: 200 twice
    C->>B: Check build and readiness
    C->>B: Read 3
    B-->>C: 200
    C->>B: Read 4 with 1000 ms delay
    B-->>C: 504 after read budget expires
    C->>A: Recheck build and readiness
    C->>A: Reads 5 and 6
    A-->>C: 200 twice
```

| Run | Reads 1–2 | Read 3 | Read 4 | Reads 5–6 |
| --- | --- | --- | --- | --- |
| Default | v1 · 200 | v2 · 200 | v2 · 504 | v1 · 200 |
| `--healthy` | v1 · 200 | v2 · 200 | v2 · 200 | v2 · 200 |

Exit 0 means the observed sequence and log checks matched the selected
scenario, including the expected 504. A nonzero exit means verification or
setup failed. Redirect stdout to save the JSON. Build messages go to stderr.

The two builds use the same service code with distinct version metadata.
The client injects the delay into one request. Routing is local and sequential.
Azure deployment, ingress and live rollback remain untested. See the
[upgrade and report guide](docs/LOCAL-ROLLBACK.md) and
[previous service preview](https://github.com/pouriajamali/azure-service-operations-lab/releases/tag/v0.1.0-preview.1).

## Additional local checks

The last command also requires PowerShell 7.

```sh
python tests/test_rollback.py
dotnet run --project tests/Verify -c Release
dotnet publish src/Api -c Release -o artifacts/api --no-self-contained
python scripts/http_check.py --dll artifacts/api/Api.dll
pwsh -File tests/TrafficChecks.ps1
```

The HTTP harness starts disposable loopback processes. It checks healthy and
unready configurations, actual cooperative timeouts, recovery and JSON logs.
The PowerShell checks mock the CLI to verify traffic-change guards; they are not
a cloud rollback. Neither harness sends data to Azure. The `LAB_DEPENDENCY_TOKEN` used by the HTTP harness is
a synthetic sentinel; the service checks its presence without returning it.

To inspect the API yourself in PowerShell:

```powershell
$env:LAB_DEPENDENCY_TOKEN = 'synthetic-local-value'
$env:ASPNETCORE_URLS = 'http://127.0.0.1:5088'
dotnet run --project src/Api -c Release
```

Open `/version`, `/health/live`, `/health/ready`, `/api/reference`, or
`/api/reference?delayMs=1000`. The final request should return 504. Stop with Ctrl+C.

## Azure deployment design (untested in the cloud)

```mermaid
flowchart LR
  Review[Reviewed image digest] --> ACA[Container Apps revision]
  KV[Key Vault lab secret] -->|managed identity reference| ACA
  ACA -->|JSON request logs| Logs[Log Analytics]
  Probes[Startup / live / ready probes] --> ACA
  Operator[Operator verifies health + version] --> Traffic[Explicit revision traffic]
  Traffic --> ACA
```

1. [Foundation](infra/foundation.bicep): consumption environment, capped log
   workspace, user-assigned identity and Key Vault secret-reader role.
2. [Application](infra/application.bicep): HTTPS ingress, Key Vault reference,
   probes and at most one replica per revision. Initial deployment only.
3. [Deployment and rollback runbook](docs/AZURE-RUNBOOK.md): account/cost gates,
   exact image identity, candidate validation and explicit traffic readback.
4. [Monitoring queries](docs/monitoring.kql): request errors and duration by
   revision, plus platform logs. No invented latency or reliability targets.

## Decisions worth reviewing

- A read budget covers waiting for a slot as well as execution. Cancellation is
  cooperative. If work ignores it, that work keeps its slot until it finishes;
  the code does not claim that timed-out work has stopped.
- A live process can be unready. Readiness checks the synthetic required setting;
  it does not prove that a real downstream service is reachable.
- No retries on writes: this API has no payment, order or other write endpoint.
- The app logs route categories, status, duration and a generated correlation ID.
  It does not log token values, query strings or arbitrary caller-supplied paths.
- Traffic rollback restores a selected application revision. It does not restore
  data or undo app-wide secret/configuration changes.

## Scope and attribution

Independent synthetic portfolio sample, developed with AI assistance and reviewed
through explicit tests. No employer source or data. In-process concurrency limits
are per replica; this is not a distributed admission protocol or production trading
service. Templates compiling and CI passing do not establish practical Azure
operations experience. See [evidence requirements](docs/EVIDENCE.md) and
[release notes](CHANGELOG.md).

The [MIT license](LICENSE) covers the original project code and documentation by Pouria Jamali. External services, dependencies and third-party materials retain their own terms.

GitHub Actions is disabled. Workflow links describe earlier runs or configuration. Use the local checks above for this revision.
