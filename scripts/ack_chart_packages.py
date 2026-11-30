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
    "rds-chart": ("1.15.1", "dd900cf9ae7003c5f5268b187fb6534b0495b7d7",
                  "2816fc75031873d37d653438de2322f0297719b5794e6930b16474420076567e"),
    "s3-chart": ("1.16.0", "b01d9c1cd40c6ea6c0c7ab1ce3a8db51c6ba1ae4",
                 "2199d10d69e727d57b7a33c4478731d0add1fce964e9d48072795844b2c281e4"),
    "dynamodb-chart": ("1.16.0", "0cc8a9ee82eb1b0c920fc4d7ea87ed3973bbd53d",
                       "5349175d77125c67c69f5428bb02d6bcdfa9dc2b778918e778aad2d2fd061a2e"),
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
