from pathlib import Path
import subprocess

import yaml


ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "charts" / "cluster-admission-policies"


def render():
    result = subprocess.run(
        ["helm", "template", "cluster-admission-policies", str(CHART),
         "--namespace", "addon-cluster-admission-policies",
         "-f", str(CHART / "values.yaml"), "-f", str(CHART / "eks" / "values-eks-demo.yaml")],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    return [doc for doc in yaml.safe_load_all(result.stdout) if doc]


def test_every_policy_fails_closed_and_denies_everywhere():
    """A policy that narrows a node agent's token protects nothing in Warn or Audit, when a binding narrows its scope,
    or when an evaluation error admits the request."""
    docs = render()
    policies = {doc["metadata"]["name"]: doc for doc in docs if doc["kind"] == "ValidatingAdmissionPolicy"}
    bindings = [doc for doc in docs if doc["kind"] == "ValidatingAdmissionPolicyBinding"]
    assert policies
    for name, policy in policies.items():
        assert policy["spec"]["failurePolicy"] == "Fail", name
        constraints = policy["spec"]["matchConstraints"]
        assert not constraints.get("namespaceSelector") and not constraints.get("objectSelector"), name
        bound = [binding for binding in bindings if binding["spec"]["policyName"] == name]
        assert len(bound) == 1, name
        spec = bound[0]["spec"]
        assert spec["validationActions"] == ["Deny"], name
        assert "matchResources" not in spec and "paramRef" not in spec, name
    assert {binding["spec"]["policyName"] for binding in bindings} <= set(policies)

