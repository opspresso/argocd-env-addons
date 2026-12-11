"""A Grafana alerting change must change the Deployment so that Argo CD rolls Grafana.

Grafana reads alerting provisioning only at startup, and the grafana chart's
checksum/config leaves out `secret:` alerting entries.
"""
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
GENERATED = "charts/grafana/eks/values-eks-demo.yaml"


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy2(ROOT / "scripts/gen_values.py", repo / "scripts/gen_values.py")
    shutil.copytree(ROOT / "config", repo / "config")
    shutil.copytree(ROOT / "env", repo / "env")
    (repo / "charts/grafana").mkdir(parents=True)
    for name in ("values.yaml", "values-template.yaml.j2"):
        shutil.copy2(ROOT / "charts/grafana" / name, repo / "charts/grafana" / name)
    return repo


def checksum(repo):
    subprocess.run([sys.executable, str(repo / "scripts/gen_values.py"), "-p", "eks", "-r", "grafana"],
                   capture_output=True, text=True, check=True)
    values = yaml.safe_load((repo / GENERATED).read_text())
    return values["grafana"]["podAnnotations"]["checksum/alerting"]


def replace_once(path, old, new):
    text = path.read_text()
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new))


def test_alerting_changes_and_only_alerting_changes_move_the_checksum(repo):
    first = checksum(repo)
    assert len(first) == 64 and int(first, 16) >= 0
    assert checksum(repo) == first, "a rerun without changes must not drift"

    # A value outside alerting keeps the checksum, so Grafana does not restart for it.
    env = repo / "env/eks-demo.yaml"
    data = yaml.safe_load(env.read_text())
    data["grafana"]["hostname"] = "grafana.changed.example"
    env.write_text(yaml.safe_dump(data))
    assert checksum(repo) == first

    rules = repo / "config/node-health-alerts.yaml"
    replace_once(rules, "  - uid: addons-node-cpu-busy\n    title: Node CPU busy above 90%\n",
                 "  - uid: addons-node-cpu-busy\n    title: Node CPU busy above 95%\n")
    rule_change = checksum(repo)
    assert rule_change != first

    # Contact points and policies come from the common values.yaml.
    replace_once(repo / "charts/grafana/values.yaml", "            repeat_interval: 4h\n",
                 "            repeat_interval: 6h\n")
    assert checksum(repo) not in (first, rule_change)


def test_rendered_deployment_carries_the_generated_checksum():
    chart = ROOT / "charts/grafana"
    generated = yaml.safe_load((ROOT / GENERATED).read_text())["grafana"]["podAnnotations"]["checksum/alerting"]
    result = subprocess.run(["helm", "template", "grafana", str(chart), "-f", str(chart / "values.yaml"),
                             "-f", str(ROOT / GENERATED)], capture_output=True, text=True, check=True)
    deployment = next(doc for doc in yaml.safe_load_all(result.stdout) if doc and doc["kind"] == "Deployment")
    assert deployment["spec"]["template"]["metadata"]["annotations"]["checksum/alerting"] == generated
