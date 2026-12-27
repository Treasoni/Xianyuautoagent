"""Check the version of a Windows release before installing build dependencies."""
import json
import os
from pathlib import Path
import re
import subprocess

from fish import __version__


def release_tag(version, package, lock, ref):
    number = r"(?:0|[1-9][0-9]*)"
    if not re.fullmatch(rf"{number}\.{number}\.{number}", version):
        raise ValueError("Expected a stable version such as 0.1.0")
    if not all(v == version for v in (
        package["version"], lock["version"], lock["packages"][""]["version"]
    )):
        raise ValueError("Backend, web/package.json and web/package-lock.json versions must match")
    tag = f"v{version}"
    if ref not in ("refs/heads/main", f"refs/tags/{tag}"):
        raise ValueError(f"Expected main or tag {tag}")
    return tag


if __name__ == "__main__":
    web = Path(__file__).resolve().parents[1] / "web"
    tag = release_tag(
        __version__,
        json.loads((web / "package.json").read_text(encoding="utf-8")),
        json.loads((web / "package-lock.json").read_text(encoding="utf-8")),
        os.environ["GITHUB_REF"],
    )
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"tag={tag}", f"commit={commit}", sep="\n", file=output)
    print(f"Building {tag} from {commit}")
