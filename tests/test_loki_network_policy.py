from pathlib import Path
import subprocess

import yaml


ROOT = Path(__file__).resolve().parents[1]


def test_loki_admits_only_named_pods():
    """Loki has no authentication, so no rule may admit a whole namespace, an address range or every source."""
    path = ROOT / "charts" / "loki"
    result = subprocess.run(
        ["helm", "template", "loki", str(path), "--namespace", "addon-loki",
         "-f", str(path / "values.yaml"), "-f", str(path / "eks" / "values-eks-demo.yaml")],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    docs = [doc for doc in yaml.safe_load_all(result.stdout) if doc]
    loki = next(doc for doc in docs if doc["kind"] == "StatefulSet" and doc["metadata"]["name"] == "loki")
    pod_labels = loki["spec"]["template"]["metadata"]["labels"]
    policies = [doc for doc in docs if doc["kind"] == "NetworkPolicy"
                and all(pod_labels.get(k) == v for k, v in doc["spec"]["podSelector"]["matchLabels"].items())]
    assert len(policies) == 1
    spec = policies[0]["spec"]
    assert spec["policyTypes"] == ["Ingress"]
    for rule in spec["ingress"]:
        assert rule.get("from"), "a rule without from admits every source"
        for peer in rule["from"]:
            assert "ipBlock" not in peer
            if "namespaceSelector" in peer:
                assert peer.get("podSelector"), "a namespace without a Pod selector admits every Pod in it"
                assert peer["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"] != "istio-system"
            else:
                assert peer["podSelector"] == {}, "only Loki's own namespace is admitted by Pod selector alone"
