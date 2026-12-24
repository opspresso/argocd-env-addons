"""Recover the exact ACK chart file contents when anonymous public ECR reads are rate-limited."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import os
import subprocess
import tarfile

import yaml


# Version, upstream release commit and digest of the files in the published OCI Helm layer.
RELEASES = {
    "rds-chart": ("1.16.1", "8f70d6d2d9ca630dbaa59d48857dc70494f94cfd",
                  "9f36592d0614150fc4548f5f231e3040f09b72011c435539180c3bfbc4b6d0c0"),
    "s3-chart": ("1.17.0", "49e61c17d360fb4948797edc9f20197c87328f8a",
                 "7c220a03b7119f949e576deeb75e8f62dfc48f827c90a324c8f5c9d0a4cf14da"),
    "dynamodb-chart": ("1.17.1", "04e4095f1ebbf2e685a68246e3d84a33ea9ce3d8",
                       "fd7aa6dae9a0095c69c51783e3c9b5910574c009beebd572475ba34e3be41442"),
}


def payload_digest(archive):
    """Hash the path and bytes of every regular file, independent of tar timestamps."""
    contents = {}
    with tarfile.open(archive) as package:
        for member in package:
            if not member.isfile() or member.name in contents:
                raise ValueError(f"Unexpected entry in {archive.name}: {member.name}")
            with package.extractfile(member) as source:
                contents[member.name] = hashlib.sha256(source.read()).hexdigest()
    serialized = json.dumps(contents, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(serialized).hexdigest()


def recover_packages(chart):
    chart = Path(chart)
    deps = yaml.safe_load((chart / "Chart.yaml").read_text())["dependencies"]
    expected = {name: ("oci://public.ecr.aws/aws-controllers-k8s", release[0]) for name, release in RELEASES.items()}
    if len(deps) != len(expected) or {d["name"]: (d["repository"], d["version"]) for d in deps} != expected:
        raise ValueError("ACK dependencies have no matching verified release record")

    target = chart / "charts"
    target.mkdir(exist_ok=True)
    names = {f"{name}-{release[0]}.tgz" for name, release in RELEASES.items()}
    if any(entry.name not in names for entry in target.iterdir()):
        raise ValueError("Unexpected chart dependencies in the ACK package directory")

    with TemporaryDirectory(prefix=".ack-", dir=chart) as tmp:
        work = Path(tmp)
        for name, (version, commit, checksum) in RELEASES.items():
            repository = name.removesuffix("-chart") + "-controller"
            source = work / repository
            subprocess.run(["git", "-c", "advice.detachedHead=false", "clone", "--quiet", "--depth=1", "--branch", f"v{version}",
                            f"https://github.com/aws-controllers-k8s/{repository}.git", str(source)],
                           check=True, timeout=120)
            head = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
            if head != commit:
                raise ValueError(f"Unexpected source commit for {name} {version}")
            subprocess.run(["helm", "package", str(source / "helm"), "-d", str(work)], check=True, timeout=60)
            archive = work / f"{name}-{version}.tgz"
            if payload_digest(archive) != checksum:
                raise ValueError(f"Source package differs from the published OCI chart: {name} {version}")
        for name in sorted(names):
            os.replace(work / name, target / name)
