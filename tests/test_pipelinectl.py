import json
import os

import pytest

from pipelinectl import assess, cli, metrics, promote, rules

LEGACY = "examples/legacy"
MODERN = "examples/modern"


def by_rule(findings):
    return {f["rule"] for f in findings}


def test_legacy_examples_are_flagged_across_all_five_tools():
    found = assess.assess(LEGACY)
    assert {f["kind"] for f in found} == {"jenkins", "github", "azure", "cloudbuild", "gitlab"}
    ids = by_rule(found)
    for expected in ("J001", "J002", "J005", "J006", "J008", "J012", "G001", "G002", "G004", "G005", "G007",
                     "A001", "A002", "A004", "C001", "C002", "C003", "C005", "L001", "L002", "L003", "L004", "L005", "L006"):
        assert expected in ids, expected
    assert assess.score(found) < 30


def test_modern_examples_and_shared_library_have_no_findings():
    found = assess.assess(".")  # includes vars/ and examples/modern, excludes nothing but legacy is below
    modern = [f for f in found if not f["file"].startswith("examples/legacy")]
    assert modern == [], modern


def test_cli_exit_codes(capsys):
    assert cli.main(["assess", LEGACY]) == 1
    assert cli.main(["assess", MODERN]) == 0
    assert cli.main(["assess", MODERN, "--strict"]) == 0


def test_findings_have_a_line_and_a_fix():
    for f in assess.assess(LEGACY):
        assert f["line"] >= 1 and f["fix"]


def test_jenkins_rules_on_small_inputs():
    ids = lambda t: {r[0] for r in rules.jenkins(t)}
    assert "J001" in ids("pipeline { agent any }")
    assert "J001" not in ids("pipeline { agent { label 'linux' } options { timeout(time: 5) } }")
    assert "J007" in ids("node { sh 'ls' }")
    assert "J002" not in ids("@Library('x') _\npipeline { agent { label 'a' } }")  # policy lives in the library
    assert "J005" in ids("environment { API_TOKEN = 'abcdef123456' }")
    assert "J005" not in ids("environment { API_TOKEN = credentials('token-id') }")
    assert "J011" in ids("sh 'mvn package'") and "J011" not in ids("sh 'mvn -B package'")


def test_github_rules_pinning_and_permissions():
    sha = "a" * 40
    good = f"""
on: pull_request
permissions: {{contents: read}}
concurrency: {{group: x}}
jobs:
  b:
    runs-on: ubuntu-24.04
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@{sha}
      - uses: ./local-action
"""
    assert rules.github(good) == []
    bad = good.replace(sha, "v4").replace("permissions: {contents: read}", "")
    ids = {r[0] for r in rules.github(bad)}
    assert {"G001", "G002"} <= ids


def test_github_invalid_yaml_is_reported_not_crashed():
    assert rules.github("a: [")[0][0] == "G000"


def test_azure_and_cloudbuild_rules():
    assert {r[0] for r in rules.azure("pool:\n  vmImage: windows-latest\nsteps: []\n")} >= {"A001", "A003", "A005"}
    cb = "steps:\n  - name: gcr.io/cloud-builders/docker\n"
    ids = {r[0] for r in rules.cloudbuild(cb)}
    assert "C002" not in ids and {"C001", "C003", "C004"} <= ids


def test_metrics_success_rate_and_mttr():
    m = 60000
    builds = [
        {"result": "SUCCESS", "timestamp": 0, "duration": 10 * m},
        {"result": "FAILURE", "timestamp": 100 * m, "duration": 5 * m},
        {"result": "FAILURE", "timestamp": 110 * m, "duration": 5 * m},
        {"result": "SUCCESS", "timestamp": 160 * m, "duration": 20 * m},
        {"result": "SUCCESS", "timestamp": 200 * m, "duration": 30 * m},
    ]
    r = metrics.compute(builds)
    assert r["builds"] == 5 and r["success_rate"] == 0.6 and r["change_failure_rate"] == 0.4
    assert r["mttr_min_p50"] == 60.0  # first failure at 100 to next success at 160
    assert r["duration_min_p50"] == 20.0


def test_metrics_sample_shows_the_slowdown(tmp_path):
    builds = metrics.sample()
    first = metrics.compute([b for b in builds if b["timestamp"] < builds[len(builds) // 2]["timestamp"]])
    second = metrics.compute([b for b in builds if b["timestamp"] >= builds[len(builds) // 2]["timestamp"]])
    assert second["duration_min_p50"] > first["duration_min_p50"] * 1.4
    p = tmp_path / "b.json"
    cli.main(["metrics", str(p), "--sample"])
    assert metrics.compute(metrics.load(str(p)))["builds"] == len(builds)


def test_metrics_empty_history():
    assert metrics.compute([]) == {"builds": 0}


def test_promote_bumps_only_the_named_image():
    text = open("deploy/overlays/dev/kustomization.yaml").read()
    new = promote.bump(text, "ghcr.io/gerardrecinto/demo-service", "abc123def456")
    assert 'newTag: abc123def456' in new and "0000000" not in new
    with pytest.raises(KeyError):
        promote.bump(text, "ghcr.io/other/app", "x")


def test_promote_cli_rewrites_file(tmp_path):
    p = tmp_path / "kustomization.yaml"
    p.write_text(open("deploy/overlays/dev/kustomization.yaml").read())
    assert cli.main(["promote", str(p), "ghcr.io/gerardrecinto/demo-service", "f00dbabe1234"]) == 0
    assert "f00dbabe1234" in p.read_text()
    assert cli.main(["promote", str(p), "nope/app", "x"]) == 2


def test_manifests_parse():
    import yaml
    for path in ("deploy/argocd/applicationset.yaml", "jenkins/casc/jenkins.yaml", "examples/modern/cloudbuild.yaml"):
        assert yaml.safe_load(open(path))


def test_gitlab_rules_on_small_inputs():
    ids = lambda t: {r[0] for r in rules.gitlab(t)}
    assert "L001" in ids("image: maven:latest\nb:\n  script: [echo]")
    assert "L001" in ids("image: maven\nb:\n  script: [echo]")
    assert "L001" not in ids("image: maven:3.9.9\nb:\n  script: [echo]")
    assert "L002" in ids("b:\n  script: [echo]")
    assert "L002" not in ids("default:\n  timeout: 10m\nb:\n  script: [echo]")
    assert "L003" in ids("b:\n  variables:\n    API_TOKEN: abcdefgh1234\n  script: [echo]")
    assert "L003" not in ids("b:\n  script: [echo $API_TOKEN]")
    assert "L005" not in ids("default:\n  interruptible: true\nb:\n  script: [echo]")
    assert rules.gitlab("b: [")[0][0] == "L000"


def test_github_reusable_workflow_call_needs_no_timeout():
    wf = "on: pull_request\npermissions: {contents: read}\nconcurrency: {group: x}\njobs:\n  j:\n    uses: ./.github/workflows/java.yml\n"
    assert "G004" not in {r[0] for r in rules.github(wf)}


def test_prometheus_output_and_observability_files_use_the_same_metric_names():
    import re
    sample = {"builds": 10, "success_rate": 0.9, "change_failure_rate": 0.1, "builds_per_day": 5.0, "duration_min_p50": 8.0,
              "duration_min_p95": 12.0, "mttr_min_p50": 30.0, "mttr_min_p95": 90.0}
    text = metrics.to_prometheus(sample, 'a"b')
    names = set(re.findall(r"^([a-z0-9_]+)\{", text, re.M))
    assert 'pipeline="a\\"b"' in text and "pipeline_duration_p95_seconds{" in text
    assert "pipeline_recovery_p50_seconds{pipeline=\"a\\\"b\"} 1800.0" in text
    assert metrics.to_prometheus({"builds": 0}) == ""
    used = set()
    for path in ("deploy/observability/pipeline-delivery.dashboard.json", "deploy/observability/pipeline-alerts.yml"):
        used |= set(re.findall(r"\bpipeline_[a-z0-9_]+", open(path, encoding="utf-8").read()))
    used -= {"pipeline_delivery"}
    assert used and used <= names | {"pipeline_builds"}, used - names
    json.load(open("deploy/observability/pipeline-delivery.dashboard.json", encoding="utf-8"))
