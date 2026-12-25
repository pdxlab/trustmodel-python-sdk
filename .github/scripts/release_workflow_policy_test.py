"""Release-workflow invariants (TRUS-2639, TRUS-2640). Fails if a protection is undone.

Checks release.yml and publish-production.yml as data, and runs the two
tag-on-main steps against a throwaway git repo (needs git and bash).
Also checks that no other workflow publishes to PyPI or names a PyPI token.
Run: python .github/scripts/release_workflow_policy_test.py   (needs PyYAML)
     python .github/scripts/release_workflow_policy_test.py REL.yml PUB.yml   (check other files)
"""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parent.parent / "workflows"
VERIFIED_COMMIT = "${{ needs.verify-release.outputs.commit }}"
RELEASE_TAG_FILTER = "v[0-9]+.[0-9]+.[0-9]+"
SHA_PIN = re.compile(r"[^@\s]+@[0-9a-f]{40}")


def github_filter_matches(pattern, ref_name):
    """Match a ref name against a GitHub Actions filter pattern.

    Covers the subset the release trigger uses: '*' (any run of characters except
    '/'), '+' (one or more of the previous character or class), '[...]' classes,
    and literal characters (including '.').
    """
    rx, i = "", 0
    while i < len(pattern):
        c = pattern[i]
        if c == "[":
            j = pattern.index("]", i)
            rx += pattern[i:j + 1]
            i = j + 1
            continue
        rx += {"*": "[^/]*", "+": "+"}.get(c, re.escape(c))
        i += 1
    return re.fullmatch(rx, ref_name) is not None
WRITERS = {"create-release", "update-release"}
# TRUS-2640: the only jobs that publish, each by trusted publishing from one environment.
PUBLISHERS = {("release.yml", "publish-test"): "testpypi", ("publish-production.yml", "publish-prod"): "pypi"}
PYPI_PUBLISH = "pypa/gh-action-pypi-publish"


def _steps(job):
    return job.get("steps", []) or []


def _text(step):
    return " ".join(str(step.get(k, "") or "") for k in ("name", "uses", "run"))


def _index(job, needle):
    return next((i for i, s in enumerate(_steps(job)) if needle in _text(s)), None)


def violations(rel_path, pub_path):
    v = []
    raw = {"release.yml": Path(rel_path).read_text(), "publish-production.yml": Path(pub_path).read_text()}
    rel, pub = yaml.safe_load(raw["release.yml"]), yaml.safe_load(raw["publish-production.yml"])
    both = (("release.yml", rel), ("publish-production.yml", pub))

    # P1: no install that mixes TestPyPI and PyPI, including the release-notes text.
    if any("extra-index-url" in t for t in raw.values()):
        v.append("P1 --extra-index-url present")

    # P14: release.yml starts only for plain X.Y.Z tags, the only versions the
    # verifier and publish-production accept.
    trigger = rel.get("on", rel.get(True)) or {}
    tags = ((trigger.get("push") or {}).get("tags")) or []
    if tags != [RELEASE_TAG_FILTER]:
        v.append(f"P14 release.yml: tag trigger is {tags}, not ['{RELEASE_TAG_FILTER}']")
    for ref, want in (("v3.10.0", True), ("v10.2.33", True), ("v3.11.0rc1", False), ("vtest-ruleset", False),
                      ("v3.10", False), ("v3.10.0.1", False), ("3.10.0", False)):
        if any(github_filter_matches(t, ref) for t in tags) != want:
            v.append(f"P14 release.yml: tag {ref} {'does not start' if want else 'starts'} a release")

    # P15: two production publishes of one version never overlap.
    if pub.get("concurrency") != {"group": "publish-production-${{ inputs.version }}", "cancel-in-progress": False}:
        v.append(f"P15 publish-production.yml: concurrency is {pub.get('concurrency')}")

    for name, wf in both:
        for jn, job in wf["jobs"].items():
            for step in _steps(job):
                uses = str(step.get("uses", "") or "")
                # P16: actions are pinned to a full commit SHA (the version is in a comment).
                if uses and not uses.startswith("./") and not SHA_PIN.fullmatch(uses):
                    v.append(f"P16 {name}/{jn}: {uses} is not pinned to a commit SHA")
                # P17: no checkout leaves the job token in .git/config.
                if "actions/checkout" in uses and (step.get("with") or {}).get("persist-credentials") is not False:
                    v.append(f"P17 {name}/{jn}: checkout without persist-credentials: false")

    # P3: a wheel downloaded from TestPyPI is installed with PyPI as the only
    # index, in the workflow steps and in the release-notes text alike.
    for name, text in raw.items():
        for line in text.splitlines():
            if re.search(r"pip install .*(testpypi-dist|trustmodel-testpypi)/", line) and "--index-url https://pypi.org/simple/" not in line:
                v.append(f"P3 {name}: wheel installed without --index-url PyPI: {line.strip()[:80]}")

    for name, wf in both:
        # P4: read-only by default.
        if wf.get("permissions") != {"contents": "read"}:
            v.append(f"P4 {name}: workflow permissions are {wf.get('permissions')}")
        for jn, job in wf["jobs"].items():
            perms = job.get("permissions") or {}
            # P5: an OIDC token only in the two publish jobs; write only where a release is written.
            if "id-token" in perms and (name, jn) not in PUBLISHERS:
                v.append(f"P5 {name}/{jn}: id-token")
            if perms.get("contents") == "write" and jn not in WRITERS:
                v.append(f"P5 {name}/{jn}: contents: write")
            for step in _steps(job):
                for line in str(step.get("run", "") or "").splitlines():
                    # P2: TestPyPI only ever supplies trustmodel itself.
                    if "test.pypi.org" in line and "pip " in line and not ("pip download" in line and "--no-deps" in line):
                        v.append(f"P2 {name}/{jn}: TestPyPI used without 'pip download --no-deps'")
            # P11 (TRUS-2640): no job uses a stored PyPI token or passes one to the publish action.
            if "PYPI_API_TOKEN" in yaml.safe_dump(job):
                v.append(f"P11 {name}/{jn}: uses a PyPI token")
            for step in _steps(job):
                if PYPI_PUBLISH in str(step.get("uses", "") or ""):
                    if (name, jn) not in PUBLISHERS:
                        v.append(f"P19 {name}/{jn}: publishes to a package index")
                    if any(k in (step.get("with") or {}) for k in ("password", "user")):
                        v.append(f"P11 {name}/{jn}: publish step passes a password")

    # P18 (TRUS-2640): each publish job uses trusted publishing from its own
    # environment (the one PyPI trusts and that deploys only from v* tags),
    # holds no other permission, and runs no repository code.
    for (name, jn), env in PUBLISHERS.items():
        job = dict(both)[name]["jobs"].get(jn)
        if job is None:
            v.append(f"P18 {name}: no {jn} job")
            continue
        environment = job.get("environment")
        env_name = environment.get("name") if isinstance(environment, dict) else environment
        if env_name != env:
            v.append(f"P18 {name}/{jn}: environment is {env_name!r}, not {env!r}")
        if (job.get("permissions") or {}) != {"id-token": "write"}:
            v.append(f"P18 {name}/{jn}: permissions are {job.get('permissions')}, not exactly id-token: write")
        if not any(PYPI_PUBLISH in str(s.get("uses", "") or "") for s in _steps(job)):
            v.append(f"P18 {name}/{jn}: no {PYPI_PUBLISH} step")
        if any("actions/checkout" in str(s.get("uses", "") or "") or s.get("run") for s in _steps(job)):
            v.append(f"P18 {name}/{jn}: checks out or runs code")
        # P20 (TRUS-2754): every upload carries a PyPI attestation naming this
        # repo and workflow. Stated explicitly, so a default change upstream or
        # a deleted line can't drop it unnoticed.
        for s in _steps(job):
            if PYPI_PUBLISH in str(s.get("uses", "") or ""):
                if (s.get("with") or {}).get("attestations") not in (True, "true"):
                    v.append(f"P20 {name}/{jn}: attestations is {(s.get('with') or {}).get('attestations')!r}, not true")

    def before(job, first, then, tag):
        i, k = _index(job, first), _index(job, then)
        if i is None or k is None or i > k:
            v.append(f"{tag}: '{first}' must run before '{then}'")

    jobs_r, jobs_p = rel["jobs"], pub["jobs"]

    # P7: release run checks TestPyPI holds this run's build before installing it.
    before(jobs_r["integration-test"], "verify_testpypi_digests.py", "pip install", "P7 integration-test")

    # P10: only commits on main are released or published.
    if "tag-on-main" not in jobs_r or "merge-base --is-ancestor" not in yaml.safe_dump(jobs_r.get("tag-on-main", {})):
        v.append("P10 release.yml: no tag-on-main check")
    if "tag-on-main" not in (jobs_r["build"].get("needs") or []):
        v.append("P10 release.yml: build does not need tag-on-main")
    if "${GITHUB_SHA}^{commit}" not in yaml.safe_dump(jobs_r.get("tag-on-main", {})):
        v.append("P12 release.yml: tag-on-main does not check GITHUB_SHA, the commit this run builds")
    if "merge-base --is-ancestor" not in yaml.safe_dump(jobs_p["verify-release"]):
        v.append("P10 publish-production.yml: verify-release has no tag-on-main check")

    # P8: the dispatch input is validated before anything else.
    first = _steps(jobs_p["verify-release"])[0] if _steps(jobs_p["verify-release"]) else {}
    if r"^[0-9]+\.[0-9]+\.[0-9]+$" not in str(first.get("run", "")):
        v.append("P8 verify-release does not validate the version first")

    # P6/P9: verify in a secret-free job from the validated tag; publish-prod runs no repo code.
    va = jobs_p.get("verify-assets")
    if va is None:
        v.append("P6 publish-production.yml: no verify-assets job")
    else:
        co = next((s for s in _steps(va) if "actions/checkout" in str(s.get("uses", ""))), None)
        if co is None or (co.get("with") or {}).get("ref") != VERIFIED_COMMIT:
            v.append("P9 verify-assets does not check out the commit verify-release checked")
        if "verify-release" not in (va.get("needs") or []):
            v.append("P9 verify-assets does not need verify-release")
        if "commit" not in (jobs_p["verify-release"].get("outputs") or {}):
            v.append("P9 verify-release does not output the verified commit")
        before(va, "Check the tag still points to the verified commit", "actions/checkout", "P9 verify-assets")
        before(va, "gh release download", "verify_testpypi_digests.py", "P6 verify-assets")
        before(va, "verify_testpypi_digests.py", "actions/upload-artifact", "P6 verify-assets")
        if "environment" in va or "secrets." in yaml.safe_dump(va):
            v.append("P6 verify-assets must hold no secrets")
    pp = jobs_p["publish-prod"]
    if pp.get("needs") != "verify-assets":
        v.append(f"P6 publish-prod needs {pp.get('needs')!r}, not verify-assets")
    if any("actions/checkout" in str(s.get("uses", "")) for s in _steps(pp)):
        v.append("P9 publish-prod checks out repository code")
    if any(s.get("run") for s in _steps(pp)):
        v.append("P9 publish-prod has run steps")
    before(pp, "actions/download-artifact", "pypa/gh-action-pypi-publish", "P6 publish-prod")
    # P13: a job that creates or edits the release by tag name first checks the tag has not moved.
    for job, step, tag in ((jobs_r["create-release"], "Check the tag still points to the built commit", "P13 create-release"),
                           (jobs_p["update-release"], "Check the tag still points to the verified commit", "P13 update-release")):
        before(job, step, "softprops/action-gh-release", tag)
    if "verify-release" not in (jobs_p["update-release"].get("needs") or []):
        v.append("P13 update-release does not need verify-release")
    if "python -m build" in raw["publish-production.yml"]:
        v.append("P6 publish-production.yml rebuilds instead of publishing the tested files")
    return v


def other_workflow_violations(workflows_dir):
    """P20 (TRUS-2640): no other workflow publishes to a package index or names a PyPI token."""
    v = []
    for path in sorted(Path(workflows_dir).glob("*.y*ml")):
        if path.name in ("release.yml", "publish-production.yml"):
            continue
        text = path.read_text()
        for needle in ("PYPI_API_TOKEN", PYPI_PUBLISH, "twine upload"):
            if needle in text:
                v.append(f"P20 {path.name}: contains {needle}")
    return v


def _run_block(job, step_name):
    step = next(s for s in _steps(job) if s.get("name") == step_name)
    return step["run"]


def tag_check_failures(rel_path, pub_path):
    """Run both 'Check the tagged commit is on main' steps against a throwaway repo.

    One tag on main must pass and one tag off main must fail, in each workflow.
    """
    rel, pub = yaml.safe_load(Path(rel_path).read_text()), yaml.safe_load(Path(pub_path).read_text())
    release_step = _run_block(rel["jobs"]["tag-on-main"], "Check the tagged commit is on main")
    publish_step = _run_block(pub["jobs"]["verify-release"], "Check the tagged commit is on main")
    problems = []
    with tempfile.TemporaryDirectory() as tmp:
        git = ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]
        subprocess.run(["git", "init", "-q", tmp], check=True)
        subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "on main"], check=True)
        on_main = subprocess.run(git + ["rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        subprocess.run(git + ["update-ref", "refs/remotes/origin/main", on_main], check=True)
        subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "unreviewed"], check=True)
        subprocess.run(git + ["tag", "-a", "v1.0.0", "-m", "t", on_main], check=True)
        subprocess.run(git + ["tag", "-a", "v9.0.0", "-m", "t", "HEAD"], check=True)
        off_main = subprocess.run(git + ["rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        for version, sha, want_ok in (("1.0.0", on_main, True), ("9.0.0", off_main, False)):
            for name, block in (("release.yml/tag-on-main", release_step), ("publish-production.yml/verify-release", publish_step)):
                out = Path(tmp) / f".github_output_{version}_{name.split('/')[0]}"
                out.write_text("")
                env = dict(os.environ, GITHUB_SHA=sha, GITHUB_REF=f"refs/tags/v{version}", GITHUB_REF_NAME=f"v{version}", VERSION=version, GITHUB_OUTPUT=str(out))
                ok = subprocess.run(["bash", "-e", "-c", block], cwd=tmp, env=env, capture_output=True).returncode == 0
                if ok != want_ok:
                    problems.append(f"P10 {name}: tag v{version} ({'on' if want_ok else 'off'} main) {'passed' if ok else 'failed'}")
                # P9: verify-release hands later jobs the commit it checked.
                if name.startswith("publish") and want_ok and f"commit={sha}" not in out.read_text().splitlines():
                    problems.append(f"P9 publish-production.yml/verify-release: did not output commit={sha[:12]}")
    return problems


def tag_moved_check_failures(rel_path, pub_path):
    """Run every 'tag still points' step with a stand-in gh that reports a given commit.

    Each must pass when the tag is unchanged and fail when it has moved.
    """
    rel, pub = yaml.safe_load(Path(rel_path).read_text()), yaml.safe_load(Path(pub_path).read_text())
    verified_steps = [
        ("P9 verify-assets", _run_block(pub["jobs"]["verify-assets"], "Check the tag still points to the verified commit")),
        ("P13 update-release", _run_block(pub["jobs"]["update-release"], "Check the tag still points to the verified commit")),
    ]
    built_step = _run_block(rel["jobs"]["create-release"], "Check the tag still points to the built commit")
    b = "b" * 40
    problems = []
    with tempfile.TemporaryDirectory() as tmp:
        stub = Path(tmp) / "bin" / "gh"
        stub.parent.mkdir()
        stub.write_text('#!/usr/bin/env bash\necho "$STUB_TAG_COMMIT"\n')
        stub.chmod(0o755)
        repo = Path(tmp) / "repo"
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "built"], check=True)
        a = subprocess.run(git + ["rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        base = dict(os.environ, PATH=f"{stub.parent}:{os.environ['PATH']}", VERSION="1.0.0", GITHUB_REPOSITORY="o/r",
                    GH_TOKEN="x", GITHUB_REF_NAME="v1.0.0", GITHUB_SHA=a)
        cases = [(label, block, now, verified, want_ok)
                 for label, block in verified_steps
                 for now, verified, want_ok in ((a, a, True), (b, a, False), (a, "", False))]
        cases += [("P13 create-release", built_step, a, None, True), ("P13 create-release", built_step, b, None, False)]
        for label, block, now, verified, want_ok in cases:
            env = dict(base, STUB_TAG_COMMIT=now)
            if verified is not None:
                env["VERIFIED"] = verified
            ok = subprocess.run(["bash", "-e", "-c", block], cwd=repo, env=env, capture_output=True).returncode == 0
            if ok != want_ok:
                what = "tag unchanged" if now == a and verified != "" else ("tag moved" if now == b else "no verified commit")
                problems.append(f"{label} 'tag still points': {what} {'passed' if ok else 'failed'}")
    return problems


class ReleaseWorkflowPolicy(unittest.TestCase):
    def test_release_workflows_keep_trus_2639_protections(self):
        found = violations(WORKFLOWS / "release.yml", WORKFLOWS / "publish-production.yml")
        self.assertEqual(found, [], "\n" + "\n".join(found))

    def test_no_other_workflow_publishes(self):
        found = other_workflow_violations(WORKFLOWS)
        self.assertEqual(found, [], "\n" + "\n".join(found))

    def test_tag_moved_after_verify_release_is_caught(self):
        found = tag_moved_check_failures(WORKFLOWS / "release.yml", WORKFLOWS / "publish-production.yml")
        self.assertEqual(found, [], "\n" + "\n".join(found))

    def test_tag_on_main_checks_pass_on_main_and_fail_off_main(self):
        found = tag_check_failures(WORKFLOWS / "release.yml", WORKFLOWS / "publish-production.yml")
        self.assertEqual(found, [], "\n" + "\n".join(found))

    def test_release_notes_link_to_this_repository(self):
        for name in ("release.yml", "publish-production.yml"):
            text = (WORKFLOWS / name).read_text()
            owners = set(re.findall(r"github\.com/([^/\s]+)/trustmodel-python-sdk", text))
            self.assertEqual(owners, {"pdxlab"}, f"{name}: release notes link to the wrong repository")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        found = violations(sys.argv[1], sys.argv[2])
        if not found:
            try:
                found = tag_check_failures(sys.argv[1], sys.argv[2]) + tag_moved_check_failures(sys.argv[1], sys.argv[2])
            except (StopIteration, KeyError) as e:
                found = [f"P10 tag-on-main step missing: {e!r}"]
        print("\n".join(found) or "ok")
        sys.exit(1 if found else 0)
    unittest.main(verbosity=2)
