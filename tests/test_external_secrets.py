from pathlib import Path
import re
import unittest

from jinja2 import Environment, FileSystemLoader
import yaml

from gen_values import to_yaml


ROOT = Path(__file__).resolve().parents[1]


class ExternalSecretsAWSTests(unittest.TestCase):
    def test_stores_use_the_default_sdk_chain_on_every_platform(self):
        environment = Environment(loader=FileSystemLoader(ROOT / "charts/external-secrets"))
        environment.filters["to_yaml"] = to_yaml
        template = environment.get_template("values-template.yaml.j2")
        contexts = [yaml.safe_load(path.read_text()) for path in (ROOT / "env").glob("*.yaml")]
        local_context = yaml.safe_load((ROOT / "env/eks-demo.yaml").read_text())
        local_context.update(env="local", cluster="local-fixture", resources={"enabled": False}, aws_local={
            "profile": "fixture", "config_file": "/fixture/config", "credentials_file": "/fixture/credentials",
        })
        contexts.append(local_context)
        for context in contexts:
            if context["env"] != "local":
                context["aws_local"] = {"profile": "unused", "config_file": "/unused/config", "credentials_file": "/unused/credentials"}
            values = yaml.safe_load(template.render(context))
            with self.subTest(cluster=context["cluster"]):
                for store in values["raw"]["resources"]:
                    self.assertNotIn("auth", store["spec"]["provider"]["aws"])
                    patterns = [re.compile(pattern) for condition in store["spec"]["conditions"]
                                for pattern in condition["namespaceRegexes"]]
                    allowed = lambda namespace: any(pattern.search(namespace) for pattern in patterns)
                    self.assertEqual(allowed("agent-documents"), context.get("agent_documents_enabled", False))
                    self.assertFalse(allowed("agent-documents-tenant"))
                    for namespace in ("argocd", "addon-grafana", "agent-studio", "agent-mcps", "agent-runway", "delivery-pool", "app-delivery", "agent-ci", "agent-ci-docker", "rovr", "sample"):
                        self.assertTrue(allowed(namespace), namespace)
                    # Tenant apps and Forge Sandboxes must never read platform credentials.
                    for namespace in ("app-demo-dev", "app-delivery-dev", "agent-forge-workspaces", "rovr-sandboxes", "default", "vibemon", "agent-studio-x", "agent-runway-x", "agent-delivery", "agent-ci-forge",
                                      # agent-release reads only through its own SecretStore (argocd-env-projects charts/ci).
                                      "agent-release"):
                        self.assertFalse(allowed(namespace), namespace)
                controller = values["external-secrets"]
                if context["env"] != "local":
                    self.assertNotIn("extraVolumes", controller)
                    continue
                local = context["aws_local"]
                variables = {entry["name"]: entry["value"] for entry in controller["extraEnv"]}
                self.assertEqual(variables["AWS_PROFILE"], local["profile"])
                self.assertEqual(variables["AWS_CONFIG_FILE"], "/aws/config")
                self.assertEqual(variables["AWS_SHARED_CREDENTIALS_FILE"], "/aws/credentials")
                mounts = {entry["name"]: entry for entry in controller["extraVolumeMounts"]}
                paths = {entry["hostPath"]["path"] for entry in controller["extraVolumes"]}
                self.assertEqual(paths, {local["config_file"], local["credentials_file"]})
                for volume in controller["extraVolumes"]:
                    self.assertEqual(volume["hostPath"]["type"], "File")
                    self.assertTrue(mounts[volume["name"]]["readOnly"])
                self.assertNotIn("securityContext", controller)
                self.assertNotIn("extraVolumes", controller["webhook"])
                self.assertNotIn("extraVolumes", controller["certController"])


if __name__ == "__main__":
    unittest.main()
