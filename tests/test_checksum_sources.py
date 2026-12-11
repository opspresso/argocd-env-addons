"""Every {{ config_checksum }} hook in gen_values.py runs and its committed value is current."""
from pathlib import Path
import re

import pytest

import gen_values


ROOT = Path(__file__).resolve().parents[1]
ANNOTATION = re.compile(r'^\s+(checksum/[a-z]+): "([^"]*)"$', re.MULTILINE)


@pytest.fixture(autouse=True)
def repository_root(monkeypatch):
    monkeypatch.chdir(ROOT)


def test_every_template_that_writes_the_placeholder_has_a_source():
    users = {path.parent.name for path in (ROOT / "charts").glob("*/values-template.yaml.j2")
             if "config_checksum" in path.read_text()}
    assert users == set(gen_values.CHECKSUM_SOURCES) == {"argo-workflows", "grafana"}


@pytest.mark.parametrize("chart", sorted(gen_values.CHECKSUM_SOURCES))
def test_each_hook_wrote_the_current_checksum(chart):
    written = 0
    for path in sorted((ROOT / "charts" / chart).glob("*/values-*.yaml")):
        text = path.read_text()
        assert gen_values.CHECKSUM_PLACEHOLDER not in text
        # The template writes the annotation only for clusters that run the component.
        annotations = [value for key, value in ANNOTATION.findall(text)
                       if key == {"argo-workflows": "checksum/config", "grafana": "checksum/alerting"}[chart]]
        if not annotations:
            continue
        assert annotations == [gen_values.config_checksum(chart, text)], \
            "{}: run ./scripts/build.sh after a configuration change".format(path.relative_to(ROOT))
        written += 1
    assert written, "no generated values file of {} carries its checksum annotation".format(chart)
