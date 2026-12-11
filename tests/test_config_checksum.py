"""The controller Pod rolls when its ConfigMap changes: it reads retentionPolicy only when it starts."""

from pathlib import Path

import pytest
import yaml

import gen_values


ROOT = Path(__file__).resolve().parents[1]
VALUES = sorted((ROOT / "charts/argo-workflows/eks").glob("values-*.yaml"))


@pytest.fixture(autouse=True)
def repository_root(monkeypatch):
    monkeypatch.chdir(ROOT)


def annotation(values):
    return values["argo-workflows"]["controller"]["podAnnotations"]["checksum/config"]


@pytest.mark.parametrize("path", VALUES, ids=[path.name for path in VALUES])
def test_the_committed_checksum_matches_the_rendered_controller_configmap(path):
    text = path.read_text()
    assert annotation(yaml.safe_load(text)) == gen_values.config_checksum("argo-workflows", text), \
        "run ./scripts/build.sh after a change to the controller configuration"


def test_a_configuration_change_rolls_the_controller_and_the_annotation_does_not():
    text = (ROOT / "charts/argo-workflows/eks/values-eks-demo.yaml").read_text()
    values = yaml.safe_load(text)
    checksum = gen_values.config_checksum("argo-workflows", text)

    values["argo-workflows"]["controller"]["retentionPolicy"] = {"completed": 1000, "failed": 1000, "errored": 21}
    assert gen_values.config_checksum("argo-workflows", yaml.safe_dump(values)) != checksum

    values = yaml.safe_load(text)
    values["argo-workflows"]["controller"]["podAnnotations"]["checksum/config"] = "other"
    assert gen_values.config_checksum("argo-workflows", yaml.safe_dump(values)) == checksum

