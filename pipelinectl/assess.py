"""Find pipeline definitions under a path and run the matching rules."""
import os

from . import rules

SKIP_DIRS = {".git", "node_modules", ".terraform", "__pycache__"}


def kind_of(path):
    name = os.path.basename(path)
    norm = path.replace(os.sep, "/")
    if name.startswith("Jenkinsfile") or (("/vars/" in "/" + norm or norm.startswith("vars/")) and name.endswith(".groovy")):
        return "jenkins"
    if "/.github/workflows/" in "/" + norm and name.endswith((".yml", ".yaml")):
        return "github"
    if name in ("azure-pipelines.yml", "azure-pipelines.yaml"):
        return "azure"
    if name in ("cloudbuild.yaml", "cloudbuild.yml"):
        return "cloudbuild"
    if name == ".gitlab-ci.yml":
        return "gitlab"
    return None


def discover(root):
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for f in sorted(files):
            p = os.path.join(base, f)
            k = kind_of(p)
            if k:
                yield p, k


def assess(root):
    """Return a list of {file, kind, rule, severity, line, message, fix}."""
    results = []
    for path, kind in discover(root):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        for rule, sev, line, msg, fix in rules.RULES[kind](text):
            results.append({"file": os.path.relpath(path, root), "kind": kind, "rule": rule, "severity": sev,
                            "line": line, "message": msg, "fix": fix})
    return results


def score(findings):
    return max(0, 100 - sum(rules.WEIGHT[f["severity"]] for f in findings))
