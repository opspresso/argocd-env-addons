"""Collect Azure VM platform metrics and serial boot output from two owned resource groups."""
import datetime as dt
import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ARM = "https://management.azure.com"
COMPUTE_API = "2025-04-01"
SOURCES = {"forge": "virtualMachines", "runway": "virtualMachineScaleSets"}
TAGS = {"forge": ("forge-desktop", "forge-pool"), "runway": ("opspresso-delivery-project", "opspresso-delivery-env")}
CHUNK = 128 * 1024
OVERLAP = 64
UTC = dt.timezone.utc


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class RequestFailure(Exception):
    def __init__(self, status):
        self.status = status
        super().__init__(f"HTTP {status}")


def request(url, method="GET", headers=None, body=None, limit=8 << 20):
    # Redirects could disclose the Entra bearer token or a boot log SAS.
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=20) as res:
            data = res.read(limit + 1)
            if len(data) > limit:
                raise ValueError("response size limit")
            return res.status, res.headers, data
    except urllib.error.HTTPError as error:
        raise RequestFailure(error.code) from None


def quoted(value):
    return urllib.parse.quote(value, safe="")


class Azure:
    def __init__(self, config, http=request):
        self.config = config
        self.http = http
        self.token = None
        self.expires = 0
        self.lock = threading.Lock()

    def bearer(self):
        with self.lock:
            if time.monotonic() >= self.expires:
                payload = urllib.parse.urlencode({
                    "client_id": self.config["client_id"],
                    "grant_type": "client_credentials",
                    "scope": ARM + "/.default",
                    "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                    "client_assertion": Path(self.config["token_file"]).read_text().strip(),
                }).encode()
                url = "https://login.microsoftonline.com/" + quoted(self.config["tenant_id"]) + "/oauth2/v2.0/token"
                _, _, raw = self.http(url, "POST", {"Content-Type": "application/x-www-form-urlencoded"}, payload)
                reply = json.loads(raw)
                self.token = reply["access_token"]
                self.expires = time.monotonic() + max(0, int(reply["expires_in"]) - 120)
            return self.token

    def call(self, path, query, method="GET"):
        url = ARM + path + "?" + urllib.parse.urlencode(query)
        _, _, raw = self.http(url, method, {"Authorization": "Bearer " + self.bearer()})
        return json.loads(raw)

    def pages(self, path, version):
        # Follow only continuations of the same resource collection on public ARM.
        params = {"api-version": version}
        seen = set()
        while True:
            reply = self.call(path, params)
            yield from reply["value"]
            link = reply.get("nextLink")
            if not link:
                return
            parts = urllib.parse.urlsplit(link)
            if (parts.scheme, parts.netloc, parts.path.lower()) != ("https", "management.azure.com", path.lower()) or link in seen:
                raise ValueError("invalid ARM continuation")
            seen.add(link)
            params = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)

    def resources(self, owner):
        group = self.config[owner + "_group"]
        path = ("/subscriptions/" + quoted(self.config["subscription_id"]) + "/resourceGroups/" + quoted(group)
                + "/providers/Microsoft.Compute/" + SOURCES[owner])
        for row in self.pages(path, COMPUTE_API):
            name = row["name"]
            if not all(row.get("tags", {}).get(key) for key in TAGS[owner]):
                continue
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
                raise ValueError("invalid compute name")
            yield path + "/" + quoted(name), {"owner": owner, "resource_group": group, "resource": name}

    def instances(self, path, labels):
        if labels["owner"] == "forge":
            yield path, labels
            return
        for row in self.pages(path + "/virtualMachines", COMPUTE_API):
            instance = str(row["instanceId"])
            if not instance.isdecimal():
                raise ValueError("invalid scale set instance")
            yield path + "/virtualMachines/" + instance, {**labels, "instance_id": instance}

    def blob(self, path):
        data = self.call(path + "/retrieveBootDiagnosticsData", {
            "api-version": COMPUTE_API, "sasUriExpirationTimeInMinutes": 10,
        }, "POST")
        url = data.get("serialConsoleLogBlobUri")
        if not url:
            return None
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or not re.fullmatch(r"[a-z0-9.-]+\.blob\.core\.windows\.net", parsed.netloc):
            raise ValueError("invalid boot storage origin")
        return url


def prom_labels(labels):
    def esc(s):
        return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return "{" + ",".join(f'{key}="{esc(str(value))}"' for key, value in sorted(labels.items())) + "}"


def metrics(azure, path, labels, definitions, failure):
    # Query compatible metrics together. Omitting a dimension filter returns the resource rollup.
    groups = {}
    for definition in definitions:
        name = definition["name"]["value"]
        aggregation = definition["primaryAggregationType"]
        if aggregation.lower() == "none":
            continue
        dimensions = tuple(sorted(item["value"] for item in definition.get("dimensions", [])))
        groups.setdefault((aggregation, dimensions), []).append(name)
    end = dt.datetime.now(UTC).replace(second=0, microsecond=0)
    span = (end - dt.timedelta(minutes=15)).isoformat() + "/" + end.isoformat()
    samples = []
    for (aggregation, _), names in groups.items():
        for i in range(0, len(names), 20):
            try:
                reply = azure.call(path + "/providers/Microsoft.Insights/metrics", {
                    "api-version": "2023-10-01", "timespan": span, "interval": "PT1M", "AutoAdjustTimegrain": "true",
                    "metricnames": ",".join(names[i:i + 20]), "aggregation": aggregation,
                })
            except RequestFailure as error:
                if error.status != 400:
                    raise
                failure("metric batch", error)
                continue
            for metric in reply["value"]:
                if metric.get("errorCode", "Success") != "Success":
                    failure("metric status", ValueError("Azure metric refused"))
                    continue
                for series in metric["timeseries"]:
                    if series.get("metadatavalues"):
                        raise ValueError("unexpected disaggregated metric")
                    for point in reversed(series["data"]):
                        value = point.get(aggregation.lower())
                        if value is not None and math.isfinite(value):
                            keys = {**labels, "metric": metric["name"]["value"], "unit": metric["unit"], "aggregation": aggregation}
                            timestamp = dt.datetime.fromisoformat(point["timeStamp"].replace("Z", "+00:00")).timestamp()
                            samples.append(f"azure_compute_platform_metric{prom_labels(keys)} {value} {int(timestamp * 1000)}")
                            break
    return samples


class BootLogs:
    def __init__(self, database, loki, http=request):
        self.db = sqlite3.connect(database)
        self.db.execute("CREATE TABLE IF NOT EXISTS positions (id TEXT PRIMARY KEY, blob TEXT, pos INTEGER, tail_digest BLOB)")
        self.loki = loki
        self.http = http

    def collect(self, path, labels, url):
        parts = urllib.parse.urlsplit(url)
        blob = parts.netloc + parts.path
        row = self.db.execute("SELECT blob,pos,tail_digest FROM positions WHERE id=?", (path,)).fetchone()
        pos, digest = (row[1], row[2]) if row and row[0] == blob else (0, b"")
        # The overlap detects truncation or a replaced log at the same blob name.
        for _ in range(16):
            overlap = min(pos, OVERLAP)
            start = pos - overlap
            try:
                status, headers, data = self.http(url, headers={"Range": f"bytes={start}-{pos+CHUNK-1}"}, limit=CHUNK + OVERLAP)
            except RequestFailure as error:
                if error.status != 416:
                    raise
                if not pos:
                    return
                pos, digest = 0, b""
                continue
            match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", headers.get("Content-Range", ""))
            if status != 206 or not match or int(match[1]) != start or int(match[2]) != start + len(data) - 1:
                raise ValueError("invalid boot log range")
            if pos and hashlib.sha256(data[:overlap]).digest() != digest:
                pos, digest = 0, b""
                continue
            new = data[overlap:]
            if not new:
                return
            # Stop at a line boundary where possible. A very long single line is sent in fragments.
            if int(match[2]) + 1 < int(match[3]) and b"\n" in new:
                new = new[:new.rindex(b"\n") + 1]
            stamp = time.time_ns()
            values = []
            for line in new.split(b"\n"):
                if line.strip(b"\r"):
                    text = line.rstrip(b"\r").decode("utf-8", errors="replace")
                    text = re.sub(r"(?i)([?&]sig=)[^&\s]+", r"\1[REDACTED]", text)
                    values.append([str(stamp + len(values)), text])
            if values:
                payload = {"streams": [{"stream": {**labels, "job": "azure-compute", "source": "boot-serial"}, "values": values}]}
                status, _, _ = self.http(self.loki, "POST", {"Content-Type": "application/json"}, json.dumps(payload).encode())
                if status != 204:
                    raise RequestFailure(status)
            pos += len(new)
            digest = hashlib.sha256((data[:overlap] + new)[-OVERLAP:]).digest()
            with self.db:
                self.db.execute("INSERT OR REPLACE INTO positions VALUES (?,?,?,?)", (path, blob, pos, digest))
            if pos >= int(match[3]):
                return


class Collector:
    def __init__(self, azure, logs):
        self.azure = azure
        self.logs = logs
        self.definitions = {}
        self.errors = 0
        self.snapshot = b"azure_compute_collection_success 0\n"

    def failure(self, operation, error):
        self.errors += 1
        # Exception messages and URLs may carry SAS tokens. Retain only the failure kind or HTTP status.
        logging.warning("%s failed: %s", operation, getattr(error, "status", type(error).__name__))

    def poll(self):
        samples = []
        start_errors = self.errors
        count = 0
        now = time.monotonic()
        self.definitions = {key: item for key, item in self.definitions.items() if item[0] > now}
        for owner in SOURCES:
            try:
                for path, labels in self.azure.resources(owner):
                    count += 1
                    try:
                        if path not in self.definitions:
                            defs = list(self.azure.pages(path + "/providers/Microsoft.Insights/metricDefinitions", "2018-01-01"))
                            self.definitions[path] = (now + 3600, defs)
                        samples.extend(metrics(self.azure, path, labels, self.definitions[path][1], self.failure))
                    except Exception as error:
                        self.failure("platform metrics", error)
                    try:
                        for vm, vm_labels in self.azure.instances(path, labels):
                            try:
                                blob = self.azure.blob(vm)
                                if blob:
                                    self.logs.collect(vm, vm_labels, blob)
                            except Exception as error:
                                self.failure("serial log", error)
                    except Exception as error:
                        self.failure("instance discovery", error)
            except Exception as error:
                self.failure("resource discovery", error)
        samples.extend([
            f"azure_compute_collection_success {int(self.errors == start_errors)}",
            f"azure_compute_collection_errors_total {self.errors}",
            f"azure_compute_owned_resources {count}",
            f"azure_compute_collection_timestamp_seconds {int(time.time())}",
        ])
        self.snapshot = ("\n".join(samples) + "\n").encode()


def serve(collector):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/metrics":
                self.send_error(404)
                return
            data = collector.snapshot
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt, *args):
            pass

    return ThreadingHTTPServer(("0.0.0.0", 9822), Handler)


if __name__ == "__main__":
    config = json.loads(os.environ["AZURE_COMPUTE_CONFIG"])
    config["token_file"] = "/var/run/azure/token"
    collector = Collector(Azure(config), BootLogs("/state/positions.db", os.environ["LOKI_PUSH_URL"]))
    server = serve(collector)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    while True:
        started = time.monotonic()
        collector.poll()
        time.sleep(max(1, 60 - (time.monotonic() - started)))
