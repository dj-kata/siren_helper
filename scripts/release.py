"""Run with gh on the trusted main commit, after CI artifact download."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.app_version import validate


def api(path, data=None):
    args = ["gh", "api", "repos/{owner}/{repo}/" + path]
    if data is not None:
        args += ["--input", "-", "--method", "PATCH" if path.startswith("releases/") else "POST"]
    else:
        args += ["--paginate", "--jq", ".[] | @json"]
        return [json.loads(line) for line in subprocess.check_output(args, text=True).splitlines()]
    return json.loads(subprocess.check_output(
        args, input=json.dumps(data), text=True))


def release(env):
    version = validate(env["VERSION"])
    mode, sha = env["MODE"], env["GITHUB_SHA"]
    if mode not in ("draft", "publish") or env["GITHUB_REF"] != "refs/heads/main":
        raise ValueError("Release requires main and draft/publish")
    tag = "siren6_" + version
    archive = Path("artifact/siren6_helper.zip")
    checksum = archive.with_suffix(".zip.sha256")
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    checksum_bytes = checksum.read_bytes()
    if checksum_bytes.decode("ascii").strip() != f"{digest}  {archive.name}":
        raise ValueError("Artifact checksum mismatch")
    if any(r["tag_name"] == tag for r in api("releases?per_page=100")):
        raise ValueError("Existing release or draft")
    ref = "refs/tags/" + tag
    if any(r["ref"] == ref for r in api("git/matching-refs/tags/" + tag)):
        raise ValueError("Existing tag")
    draft = api("releases", dict(
        tag_name=tag, target_commitish=sha, draft=True, generate_release_notes=True,
        name=f"シレン6版v{version} {env['TITLE']}".rstrip(),
        prerelease=env["PRERELEASE"] == "true"))
    if not draft["draft"] or draft["target_commitish"] != sha or draft["tag_name"] != tag:
        raise ValueError("Unexpected draft")
    checksum_digest = hashlib.sha256(checksum_bytes).hexdigest()
    for file, expected in ((archive, digest), (checksum, checksum_digest)):
        asset = json.loads(subprocess.check_output([
            "gh", "api", draft["upload_url"].split("{")[0] + "?name=" + file.name,
            "-H", "Content-Type: application/octet-stream", "--input", str(file)]))
        if (asset.get("state") != "uploaded" or asset.get("size") != file.stat().st_size
                or asset.get("digest") != "sha256:" + expected):
            raise ValueError(f"Invalid asset: {file.name}")
    print(draft["html_url"])
    if mode == "publish":
        created = api("git/refs", dict(ref=ref, sha=sha))
        if created["object"]["sha"] != sha:
            raise ValueError("Unexpected tag target")
        api(f"releases/{draft['id']}", {"draft": False})


if __name__ == "__main__":
    release(os.environ)
