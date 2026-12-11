#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import yaml

from jinja2 import Environment, FileSystemLoader, StrictUndefined, TemplateError


REPONAME = "sample-addon"
PLATFORM = "eks"

# A template writes {{ config_checksum }} in a Pod annotation where the Pod reads its configuration only at start.
# gen_values replaces it with the SHA-256 of the chart's checksum source (CHECKSUM_SOURCES), so a configuration change
# changes the Pod template and Argo CD rolls the Pod. No source reads the annotation, so a rerun writes the same value.
CHECKSUM_PLACEHOLDER = "@config-checksum@"


def parse_args():
    p = argparse.ArgumentParser(description="Helm chart gen")
    p.add_argument("-r", "--reponame", default=REPONAME, help="reponame")
    p.add_argument("-p", "--platform", choices=["eks", "local"], default=PLATFORM)
    return p.parse_args()


def to_yaml(value):
    """Render an env block as YAML so a template can pass it through whole
    with `{{ block | to_yaml | indent(2, first=true) }}` instead of mapping
    every key by hand."""
    if isinstance(value, StrictUndefined):
        # Let Jinja identify the missing field before PyYAML rejects the object.
        value = str(value)
    return yaml.safe_dump(value, default_flow_style=False, allow_unicode=True).rstrip("\n")


def rendered_configmap_data(show_only):
    """Checksum source: the data of one ConfigMap, rendered by helm from values.yaml and the cluster values text.

    The data values are parsed as YAML, so the checksum follows the configuration, not the formatting of one helm
    version.
    """
    def source(reponame, values):
        chart = "charts/{}".format(reponame)
        listed = subprocess.run(["helm", "dependency", "list", chart], capture_output=True, text=True, check=True)
        if any(row.split()[-1] != "ok" for row in listed.stdout.splitlines()[1:] if row.strip()):
            subprocess.run(["helm", "dependency", "build", chart], capture_output=True, text=True, check=True)
        with tempfile.NamedTemporaryFile("w", suffix=".yaml") as file:
            file.write(values)
            file.flush()
            rendered = subprocess.run(
                ["helm", "template", reponame, chart, "--namespace", "addon-{}".format(reponame),
                 "-f", "{}/values.yaml".format(chart), "-f", file.name, "--show-only", show_only],
                capture_output=True, text=True, check=True,
            ).stdout
        data = yaml.safe_load(rendered)["data"]
        return {key: yaml.safe_load(value) for key, value in data.items()}
    return source


def values_subtree(*keys):
    """Checksum source: one subtree of the values, from values.yaml and from the cluster values text.

    Use it when the chart's Secret or ConfigMap copies the values as they are.
    """
    def dig(tree):
        for key in keys:
            tree = (tree or {}).get(key)
        return tree

    def source(reponame, values):
        with open("charts/{}/values.yaml".format(reponame), "r") as common:
            return {"values.yaml": dig(yaml.safe_load(common)), "cluster": dig(yaml.safe_load(values))}
    return source


# The checksum source of each chart whose template writes {{ config_checksum }}.
CHECKSUM_SOURCES = {
    # The controller reads retentionPolicy only when it starts.
    "argo-workflows": rendered_configmap_data(
        "charts/argo-workflows/templates/controller/workflow-controller-config-map.yaml"),
    # Grafana reads alerting provisioning (rules, contact points, policies) only at startup, and the grafana chart's
    # checksum/config leaves out `secret:` alerting entries.
    "grafana": values_subtree("grafana", "alerting"),
}


def canonical_sha256(value):
    """SHA-256 of value as sorted, compact JSON."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def config_checksum(reponame, values):
    """The value that replaces {{ config_checksum }} in the cluster values text of the chart."""
    return canonical_sha256(CHECKSUM_SOURCES[reponame](reponame, values))


def gen_repos(args, ext="yaml"):
    template_name = "values-template.{}".format(ext)
    chart_path = "charts/{}".format(args.reponame)
    template_path = "{}/{}".format(chart_path, template_name)

    if os.path.exists(template_path):
        print("# gen_values", template_path)

        e = Environment(
            loader=FileSystemLoader("{}/".format(chart_path)),
            undefined=StrictUndefined,
        )
        e.filters["to_yaml"] = to_yaml
        if args.reponame in CHECKSUM_SOURCES:
            e.globals["config_checksum"] = CHECKSUM_PLACEHOLDER
        if args.reponame == "grafana":
            alerts = Path(__file__).resolve().parents[1] / "config" / "node-health-alerts.yaml"
            e.globals["node_health_alerting"] = yaml.safe_load(alerts.read_text())
            alerts = Path(__file__).resolve().parents[1] / "config" / "cni-health-alerts.yaml"
            e.globals["cni_health_alerting"] = yaml.safe_load(alerts.read_text())
            alerts = Path(__file__).resolve().parents[1] / "config" / "workload-health-alerts.yaml"
            e.globals["workload_health_alerting"] = yaml.safe_load(alerts.read_text())
        if args.reponame == "prometheus-stack":
            alerts = Path(__file__).resolve().parents[1] / "config" / "workspace-alerts.yaml"
            e.globals["workspace_alert_groups"] = yaml.safe_load(alerts.read_text())["groups"]
        try:
            t = e.get_template(template_name)
        except TemplateError as error:
            raise ValueError("{}: {}".format(template_path, error)) from error

        gen_values(t, args.reponame, args.platform)
        return True
    return False


def gen_values(t, reponame, platform):
    outputs = []
    for env_file in sorted(os.listdir("env")):
        if env_file.endswith(".yaml"):
            env_path = "env/{}".format(env_file)
            try:
                with open(env_path, "r") as variables:
                    v = yaml.safe_load(variables)
            except yaml.YAMLError as error:
                raise ValueError("{}: invalid YAML: {}".format(env_path, error)) from error

            if not isinstance(v, dict):
                raise ValueError("{} must contain a YAML mapping".format(env_path))
            if v.get("env") not in ("eks", "local"):
                raise ValueError("{}: 'env' must be eks or local".format(env_path))
            if v.get("cluster") != env_file[:-5]:
                raise ValueError("{}: 'cluster' must match the filename ({})".format(env_path, env_file[:-5]))

            if v["env"] != platform:
                continue

            try:
                rendered = t.render(v)
            except (TemplateError, yaml.YAMLError) as error:
                raise ValueError("{} with charts/{}/{}: {}".format(env_path, reponame, t.name, error)) from error
            if CHECKSUM_PLACEHOLDER in rendered:
                try:
                    checksum = config_checksum(reponame, rendered)
                except (subprocess.CalledProcessError, KeyError, TypeError, yaml.YAMLError) as error:
                    detail = getattr(error, "stderr", "") or error
                    raise ValueError("{} with charts/{}: config checksum: {}".format(env_path, reponame, detail)) from error
                rendered = rendered.replace(CHECKSUM_PLACEHOLDER, checksum)
            outputs.append((env_file, rendered))

    # Validate every environment before replacing any existing output for this template.
    save_root = "charts/{}/{}".format(reponame, platform)
    for env_file, rendered in outputs:
        save_path = "{}/values-{}".format(save_root, env_file)
        os.makedirs(save_root, exist_ok=True)
        with open(save_path, "w") as file:
            print("# save", save_path)
            file.write(rendered)


def main():
    args = parse_args()

    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    os.makedirs("build", exist_ok=True)
    os.makedirs("charts", exist_ok=True)

    try:
        found_yaml = gen_repos(args, "yaml")
        found_jinja = gen_repos(args, "yaml.j2")
        if not (found_yaml or found_jinja):
            raise ValueError("charts/{}: values template not found".format(args.reponame))
    except (OSError, ValueError) as error:
        print("ERROR: {}".format(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
