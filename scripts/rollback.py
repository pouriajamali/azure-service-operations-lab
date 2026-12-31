"""Build two local revisions and correlate each read with its serving process."""
import argparse
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
DOTNET = os.environ.get("DOTNET_EXE", "dotnet")
LOOPBACK = "http://127.0.0.1:"
VERSION = "0.2.0-preview.1"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def build(directory, revision):
    target = directory / revision
    subprocess.run([
        DOTNET, "publish", "src/Api", "-c", "Release", "--no-self-contained",
        "-o", str(target), "-p:Version=" + VERSION + "+" + revision,
        "-p:IncludeSourceRevisionInInformationalVersion=false",
    ], cwd=ROOT, check=True, stdout=sys.stderr)
    return target / "Api.dll"


def records(log):
    with log.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.endswith("\n") and line.startswith("{"):
                yield json.loads(line)


def wait_for(process, log, find, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        require(process.poll() is None, "API exited unexpectedly")
        for item in records(log):
            result = find(item)
            if result is not None:
                return result
        time.sleep(0.025)
    raise RuntimeError("API listener or matching log entry missing")


def listener(item):
    message = item.get("Message", "")
    prefix = "Now listening on: " + LOOPBACK
    if message.startswith(prefix):
        return int(message[len(prefix):])


@contextmanager
def serve(dll, revision):
    log = dll.parent / "requests.log"
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(("ASPNETCORE_", "LAB_", "KESTREL__", "LOGGING__"))}
    env.update(CONTAINER_APP_REVISION=revision, LAB_DEPENDENCY_TOKEN="synthetic",
               SOURCE_COMMIT="local-drill", ASPNETCORE_ENVIRONMENT="Production")
    with log.open("wb") as out:
        process = subprocess.Popen(
            [DOTNET, str(dll), "--urls", LOOPBACK + "0"], cwd=dll.parent,
            env=env, stdout=out, stderr=subprocess.STDOUT)
        try:
            port = wait_for(process, log, listener, 30)

            def get(path):
                client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    client.request("GET", path)
                    response = client.getresponse()
                    body = response.read()
                    correlation = response.getheader("X-Correlation-Id")
                    require(correlation and len(correlation) == 32, "missing correlation")
                    return response.status, json.loads(body) if body else {}, correlation
                finally:
                    client.close()

            def read(delay):
                status, body, cid = get(f"/api/reference?delayMs={delay}")

                def match(item):
                    state = item.get("State", {})
                    if state.get("CorrelationId") == cid:
                        return state

                entry = wait_for(process, log, match, 5)
                require(entry["Status"] == status and entry["Route"] == "/api/reference",
                        "response disagrees with process log")
                if status == 200:
                    require(body.get("value") == "SYNTHETIC-REFERENCE", "unexpected read")
                if status == 504:
                    require(body.get("error") == "cooperative_read_budget_expired", "wrong fault")
                return status, cid

            def probe():
                status, identity, _ = get("/version")
                require(status == 200 and identity["revision"] == revision and
                        identity["build"] == VERSION + "+" + revision, "wrong build or revision")
                require(get("/health/ready")[0] == 200, "unready " + revision)
                return identity["build"]

            yield probe, read
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def route(servers, inject):
    rows, probes = [], []

    def select(name):
        probe, read = servers[name]
        identity = probe()
        probes.append(dict(beforeRequest=len(rows) + 1, revision=name, build=identity, ready=True))
        return name, read

    active, read = select("v1")
    for number in range(1, 7):
        if number == 3:
            active, read = select("v2")
        delay = 1000 if inject and active == "v2" and number == 4 else 0
        status, cid = read(delay)
        rows.append(dict(request=number, revision=active, delayMs=delay, status=status,
                         correlationId=cid, logMatched=True))
        if active == "v2" and status == 504:
            active, read = select("v1")
        else:
            require(status == 200, "unexpected HTTP status " + str(status))
    require(len({row["correlationId"] for row in rows}) == len(rows), "repeated correlation")
    return dict(mode="loopback", injected=inject, probes=probes, requests=rows,
                finalRevision=active)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--healthy", action="store_true", help="omit the delayed read")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ops-") as temp:
        builds = [build(Path(temp), rev) for rev in ("v1", "v2")]
        with serve(builds[0], "v1") as baseline, serve(builds[1], "v2") as candidate:
            report = route({"v1": baseline, "v2": candidate}, not args.healthy)
    expected = [("v1", 200)] * 2 + [("v2", 200)] * 4
    if not args.healthy:
        expected[3:] = [("v2", 504), ("v1", 200), ("v1", 200)]
    actual = [(r["revision"], r["status"]) for r in report["requests"]]
    require(actual == expected, f"unexpected request sequence: {actual} (expected {expected})")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
