import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile

import pytest
import yaml

import validate
from ack_chart_packages import payload_digest, recover_packages


def package(destination, entries):
    with tarfile.open(destination, "w:gz") as archive:
        for name, data, timestamp in entries:
            member = tarfile.TarInfo(name)
            member.size, member.mtime = len(data), timestamp
            archive.addfile(member, io.BytesIO(data))


def test_payload_commits_to_paths_and_bytes_and_rejects_duplicate_names(tmp_path):
    file = tmp_path / "chart.tgz"
    package(file, [("chart/templates/app.yaml", b"original", 1)])
    expected = hashlib.sha256(json.dumps({"chart/templates/app.yaml": hashlib.sha256(b"original").hexdigest()},
                                         separators=(",", ":")).encode()).hexdigest()
    assert payload_digest(file) == expected
    package(file, [("chart/templates/app.yaml", b"original", 2)])
    assert payload_digest(file) == expected
    package(file, [("chart/templates/other.yaml", b"original", 1)])
    assert payload_digest(file) != expected
    package(file, [("chart/templates/app.yaml", b"changed", 1)])
    assert payload_digest(file) != expected
    package(file, [("chart/a", b"one", 0), ("chart/a", b"two", 0)])
    with pytest.raises(ValueError, match="Unexpected entry"):
        payload_digest(file)


def test_unrecorded_ack_version_cannot_use_an_older_release(tmp_path):
    chart = yaml.safe_load((Path(__file__).resolve().parents[1] / "charts/aws-controllers/Chart.yaml").read_text())
    chart["dependencies"][0]["version"] = "0.0.0"
    (tmp_path / "Chart.yaml").write_text(yaml.safe_dump(chart))
    with pytest.raises(ValueError, match="verified release record"):
        recover_packages(tmp_path)


@pytest.mark.parametrize("chart,error,recover", [
    ("aws-controllers", "public.ecr.aws returned 429", True),
    ("other", "public.ecr.aws returned 429", False),
    ("aws-controllers", "public.ecr.aws returned 401", False),
])
def test_recovery_applies_only_to_rate_limited_ack_charts(chart, error, recover, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess([], 1, "", error))
    attempted = []
    monkeypatch.setattr(validate, "recover_packages", attempted.append)
    result = validate.update_dependencies(f"charts/{chart}")
    assert attempted == ([f"charts/{chart}"] if recover else [])
    assert result == (None if recover else error)
