import datetime as dt
import importlib.util
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest


source = Path(__file__).parents[1] / "charts/alloy/files/azure_compute.py"
spec = importlib.util.spec_from_file_location("azure_compute", source)
compute = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compute)


class Fixture:
    def __init__(self, tmp_path):
        token = tmp_path / "token"
        token.write_text("test-assertion")
        self.config = dict(client_id="client", tenant_id="tenant", subscription_id="sub", token_file=str(token),
                           forge_group="desktops", runway_group="apps")
        self.data = b"first\n"
        self.pushes = []
        self.calls = []
        self.fail_push = False
        self.azure = compute.Azure(self.config, self.http)
        self.logs = compute.BootLogs(tmp_path / "positions.db", "http://loki/loki/api/v1/push", self.http)
        self.collector = compute.Collector(self.azure, self.logs)

    def http(self, url, method="GET", headers=None, body=None, limit=None):
        p = urlsplit(url)
        self.calls.append((p.netloc, p.path))
        if p.netloc == "login.microsoftonline.com":
            assert parse_qs(body.decode())["client_assertion"] == ["test-assertion"]
            data = {"access_token": "test-token", "expires_in": 3600}
        elif p.netloc == "management.azure.com":
            assert headers["Authorization"] == "Bearer test-token"
            if p.path.endswith("/metricDefinitions"):
                data = {"value": [{"name": {"value": "Percentage CPU"}, "primaryAggregationType": "Average"}]}
            elif p.path.endswith("/metrics"):
                assert parse_qs(p.query)["metricnames"] == ["Percentage CPU"]
                stamp = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
                data = {"value": [{"name": {"value": "Percentage CPU"}, "unit": "Percent",
                                   "timeseries": [{"data": [{"timeStamp": stamp, "average": 42}]}]}]}
            elif p.path.endswith("/retrieveBootDiagnosticsData"):
                assert method == "POST"
                data = {"serialConsoleLogBlobUri": "https://store.blob.core.windows.net/log?sig=private",
                        "consoleScreenshotBlobUri": "https://store.blob.core.windows.net/screenshot?sig=private"}
            elif p.path.endswith("/scale/virtualMachines"):
                data = {"value": [{"instanceId": "3"}]}
            elif p.path.endswith("/virtualMachines"):
                data = {"value": [{"name": "desktop", "tags": dict.fromkeys(compute.TAGS["forge"], "owned")},
                                  {"name": "other", "tags": {"forge-pool": "partial"}}]}
            elif p.path.endswith("/virtualMachineScaleSets"):
                data = {"value": [{"name": "scale", "tags": dict.fromkeys(compute.TAGS["runway"], "owned")}]}
            else:
                raise AssertionError(p.path)
        elif p.netloc == "store.blob.core.windows.net":
            assert "Authorization" not in headers and p.path == "/log"
            start, end = map(int, re.fullmatch(r"bytes=(\d+)-(\d+)", headers["Range"]).groups())
            if start >= len(self.data):
                raise compute.RequestFailure(416)
            chunk = self.data[start:end + 1]
            return 206, {"Content-Range": f"bytes {start}-{start + len(chunk) - 1}/{len(self.data)}"}, chunk
        elif p.netloc == "loki":
            if self.fail_push:
                raise compute.RequestFailure(503)
            self.pushes.extend(json.loads(body)["streams"])
            return 204, {}, b""
        else:
            raise AssertionError(p.netloc)
        return 200, {}, json.dumps(data).encode()


def test_scopes_metrics_and_resumes_both_serial_streams(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.collector.poll()
    text = fixture.collector.snapshot.decode()
    assert "azure_compute_collection_success 1" in text
    assert 'azure_compute_owned_resources 2' in text
    assert text.count(" 42 ") == 2
    assert 'resource="desktop"' in text and 'resource="scale"' in text
    assert sorted(s["stream"]["owner"] for s in fixture.pushes) == ["forge", "runway"]
    assert fixture.pushes[1]["stream"]["instance_id"] == "3"
    assert not any("other" in path or "screenshot" in path for _, path in fixture.calls)

    fixture.data += b"second\n"
    fixture.fail_push = True
    fixture.collector.poll()
    assert "azure_compute_collection_success 0" in fixture.collector.snapshot.decode()
    fixture.logs.db.close()
    fixture.logs = compute.BootLogs(tmp_path / "positions.db", "http://loki/loki/api/v1/push", fixture.http)
    fixture.collector = compute.Collector(fixture.azure, fixture.logs)
    fixture.fail_push = False
    fixture.collector.poll()
    fixture.collector.poll()
    assert [s["values"][0][1] for s in fixture.pushes] == ["first", "first", "second", "second"]
    fixture.data = b"rebooted\n"
    fixture.collector.poll()
    assert [s["values"][0][1] for s in fixture.pushes[-2:]] == ["rebooted", "rebooted"]


def test_arm_continuation_cannot_move_to_another_scope(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.azure.call = lambda *a: {"value": [], "nextLink": "https://management.azure.com/other?token=x"}
    with pytest.raises(ValueError, match="continuation"):
        list(fixture.azure.resources("forge"))


def test_untrusted_boot_storage_is_refused(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.azure.call = lambda *a: {"serialConsoleLogBlobUri": "https://malicious.test/asset?secret=x"}
    with pytest.raises(ValueError, match="origin"):
        fixture.azure.blob("/vm")


def test_loki_blocked_ingestion_keeps_checkpoint(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.collector.poll()
    fixture.data += b"a new line\n"

    def blocked(url, *args, **kwargs):
        if url.startswith("http://loki/"):
            return 260, {}, b""
        return fixture.http(url, *args, **kwargs)

    fixture.logs.http = blocked
    fixture.collector.poll()
    assert "azure_compute_collection_success 0" in fixture.collector.snapshot.decode()
    fixture.logs.http = fixture.http
    fixture.collector.poll()
    assert [stream["values"][0][1] for stream in fixture.pushes[-2:]] == ["a new line", "a new line"]


def test_sas_signatures_do_not_enter_loki_or_checkpoint(tmp_path):
    fixture = Fixture(tmp_path)
    fixture.data = b"download: https://store.blob.core.windows.net/item?sv=1&sig=sample-secret\n"
    fixture.collector.poll()
    assert fixture.pushes and "sample-secret" not in json.dumps(fixture.pushes)
    assert all("sample-secret" not in str(row) and "sig=" not in str(row)
               for row in fixture.logs.db.execute("SELECT * FROM positions"))
