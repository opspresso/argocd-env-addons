"""agent* repository CI (argocd-env-projects charts/ci): its AppProject grants four namespaces and five admission policies by name."""
import re
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def application_set():
    return yaml.safe_load((ROOT / "addons/eks/agent-ci.yaml").read_text())


def contexts():
    for path in sorted((ROOT / "env").glob("*.yaml")):
        context = yaml.safe_load(path.read_text())
        if "agent_ci" in context:
            yield context


NAMESPACES = ["agent-ci", "agent-ci-docker", "agent-ci-forge", "agent-release"]


def test_the_project_grants_only_the_ci_namespaces_and_their_admission_policies():
    clusters = list(contexts())
    assert clusters
    for context in clusters:
        values = yaml.safe_load((ROOT / f"charts/argo-cd/{context['env']}/values-{context['cluster']}.yaml").read_text())
        project = next(r for r in values["raw"]["resources"] if r["kind"] == "AppProject" and r["metadata"]["name"] == "ci")
        spec = project["spec"]
        assert spec["clusterResourceWhitelist"] == [{"group": "", "kind": "Namespace", "name": n} for n in NAMESPACES] + [
            {"group": "admissionregistration.k8s.io", "kind": kind, "name": policy}
            for policy in ["agent-ci-forge-sandboxes", "agent-ci-task-results", "agent-release-pods", "agent-release-workflows",
                           "agent-release-secret-stores"]
            for kind in ["ValidatingAdmissionPolicy", "ValidatingAdmissionPolicyBinding"]
        ]
        assert spec["destinations"] == [{"name": context["cluster"], "namespace": n} for n in NAMESPACES]
        assert spec["sourceRepos"] == ["https://github.com/opspresso/argocd-env-projects.git"]
        assert {"group": "*", "kind": "*"} not in spec["namespaceResourceWhitelist"]
        # charts/ci renders CronWorkflow agent-forge-sandbox-pins with the GitHub App; the controller makes its Workflows.
        kinds = {(k["group"], k["kind"]) for k in spec["namespaceResourceWhitelist"]}
        assert {("argoproj.io", "WorkflowTemplate"), ("argoproj.io", "CronWorkflow")} <= kinds
        assert ("argoproj.io", "Workflow") not in kinds


def test_the_application_syncs_charts_ci_into_its_namespace():
    template = application_set()["spec"]["template"]["spec"]
    assert template["project"] == "ci"
    assert template["destination"]["namespace"] == "agent-ci"
    assert template["source"]["repoURL"] == "https://github.com/opspresso/argocd-env-projects.git"
    assert template["source"]["path"] == "charts/ci"
    # The cluster runs a pinned commit of charts/ci: app-delivery's in-cluster deploy key can push to argocd-env-projects main.
    assert template["source"]["targetRevision"] == "{{agent_ci.revision}}"
    assert template["source"]["helm"]["valuesObject"] == {
        "hooks": {"host": "ci-hooks.{{hostname.public}}"},
        "apiServer": {"cidrs": ["{{agent_ci.api_server_cidr}}"]},
        "scratchRegistry": "{{agent_ci.scratch_registry}}",
        "release": {
            "registry": "{{agent_ci.release_registry}}",
            "secretsRoleArn": "{{agent_ci.release_secrets_role_arn}}",
        },
        "githubApp": {
            "id": "{{agent_ci.github_app_id}}",
            "installationId": "{{agent_ci.github_app_installation_id}}",
            "secretsRoleArn": "{{agent_ci.github_app_secrets_role_arn}}",
            "workflowsUrl": "https://{{agent_ci.workflows_hostname}}",
        },
    }
    assert "CreateNamespace=true" in template["syncPolicy"]["syncOptions"]
    assert template["syncPolicy"]["managedNamespaceMetadata"]["labels"] == {"pod-security.kubernetes.io/enforce": "baseline"}


def test_every_generated_cluster_sets_the_values_the_chart_requires():
    for entry in application_set()["spec"]["generators"][0]["git"]["files"]:
        context = yaml.safe_load((ROOT / entry["path"]).read_text())
        assert context["hostname"]["public"]
        cidr = context["agent_ci"]["api_server_cidr"]
        assert cidr.endswith("/32"), cidr
        # An ECR repository prefix: agent-forge verify pushes under it, and agent-ci-forge admits only its images.
        registry = context["agent_ci"]["scratch_registry"]
        assert re.fullmatch(r"\d{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com/[a-z0-9-]+", registry), registry
        # The release publishes to the prod agent-forge repository of the same account and region.
        release = context["agent_ci"]["release_registry"]
        assert release == registry.rsplit("/", 1)[0] + "/agent-forge", release
        # A full commit SHA. A branch or tag would let a push to argocd-env-projects reach charts/ci without a bump here.
        revision = context["agent_ci"]["revision"]
        assert isinstance(revision, str) and re.fullmatch(r"[0-9a-f]{40}", revision), revision
        account = registry.split(".", 1)[0]
        assert context["agent_ci"]["release_secrets_role_arn"] == f"arn:aws:iam::{account}:role/agent-release-secrets"
        assert context["agent_ci"]["github_app_secrets_role_arn"] == f"arn:aws:iam::{account}:role/agent-release-github-app"
        # Strings, so that the chart's `and .Values.githubApp.id .Values.githubApp.installationId` sees non-empty IDs.
        for key in ["github_app_id", "github_app_installation_id"]:
            assert re.fullmatch(r"[1-9][0-9]*", context["agent_ci"][key]), key
