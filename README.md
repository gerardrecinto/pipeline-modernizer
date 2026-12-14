# pipeline-modernizer

**Live site: [https://gerardrecinto.github.io/pipeline-modernizer/](https://gerardrecinto.github.io/pipeline-modernizer/)**

Find what is wrong with a CI/CD estate, measure it, and a worked modern target: a Jenkins shared library, Jenkins as code, ephemeral Kubernetes agents and Argo CD promotion. The same Java build is also written for GitHub Actions (with a reusable workflow), GitLab CI, Azure Pipelines, Cloud Build and Dagger.

```
python3 -m pip install pyyaml pytest
python3 -m pipelinectl assess examples/legacy       # 28 findings, score 0
python3 -m pipelinectl assess examples/modern       # clean
python3 -m pipelinectl metrics /tmp/builds.json --sample && python3 -m pipelinectl metrics /tmp/builds.json
```

With Docker and the [Dagger CLI](https://docs.dagger.io/install): `dagger call check` runs the Java build, the tests and the assessment in containers.

## What is in it

| Path | What |
|---|---|
| `pipelinectl/` | `assess` (Jenkinsfile, GitHub Actions, GitLab CI, Azure Pipelines, Cloud Build rules), `metrics` (success rate, p50 and p95 duration, time to recover from a Jenkins build history, optional Prometheus text output), `promote` (bump an image tag in a kustomize overlay) |
| `vars/javaServicePipeline.groovy` | Jenkins shared library step: Kubernetes pod agent, timeout, retention, no concurrent deploys, tests, image build with Kaniko, promotion commit |
| `jenkins/` | JCasC file, plugin list, controller Dockerfile: zero executors, agent pods, library registered |
| `deploy/helm/`, `deploy/observability/` | A Helm chart for the service, Prometheus alert rules and a Grafana dashboard for the delivery metrics (`pipelinectl metrics --prometheus` feeds them) |
| `deploy/` | Kustomize base and dev, staging, prod overlays; Argo CD ApplicationSet with auto sync for dev and staging, manual for prod |
| `dagger/` | A Dagger module (Go). `check` runs in parallel: `verify` (Maven), `test`, `assess`, `helm` (lint and render), `observability` (promtool), `scan` (Trivy: dependencies, secrets, Dockerfile, Helm and Kubernetes misconfiguration), `sast` (Semgrep) and `scan-image` (Trivy on the built image). Also `image` and `jar`. Same containers on a laptop and in CI, with caches. |
| `examples/legacy`, `examples/modern` | The same service badly and well in five CI tools; tests assert the first is flagged and the second is clean |
| `app/` | Small Java 17 service with JUnit tests the pipelines build |
| `docs/ASSESSMENT.md` | How to assess an estate in a week: inventory, measure, interview, whiteboard |
| `docs/DESIGN.md` | Target architecture, each decision with its alternative and cost, migration phases, tool concept mapping |

## Job requirements to code

| Requirement | Where |
|---|---|
| Design and modernize CI/CD, not just use it | `vars/`, `jenkins/`, `docs/DESIGN.md` |
| Assess current processes, recommend improvements | `pipelinectl assess`, `docs/ASSESSMENT.md` |
| Jenkins architecture, pipeline strategy, troubleshooting | library, JCasC, rules J001 to J012 |
| GCP and Azure | Cloud Build and Azure Pipelines definitions, `serviceAccount` and service-connection rules |
| Argo CD, GitHub Actions, Azure DevOps, Cloud Build | `deploy/argocd`, `examples/modern/*` |
| Kubernetes, containers | agent pods, Kaniko image build, kustomize overlays |
| Git workflows and release strategy | trunk-based decision and hotfix path in `docs/DESIGN.md`, promotion by commit |
| Bash, Python, Groovy, scripting | `pipelinectl` (Python), library (Groovy) |
| Java builds | `app/`, `mvn -B verify` in all five tools |
| Pipeline metrics and reliability tracking | `pipelinectl metrics` |
| Security and consistency across teams | secret, pipe-to-shell, unpinned action and permission rules; policy lives once in the library |
| Document designs and standards | `docs/` |

## What is verified

- `python3 -m pytest tests`: rules on legacy and modern examples, metrics math, promotion.
- `cd app && mvn -B verify`: the sample service builds and its tests pass.
- `kubectl kustomize deploy/overlays/<env>` renders for all three environments.
- The YAML files parse. CI runs all of the above.

Not verified: the Groovy library, JCasC file and Argo CD ApplicationSet have not run against a live Jenkins or Argo CD, and the Cloud Build and Azure Pipelines files have not run on those services. The image `ghcr.io/gerardrecinto/demo-service` is a placeholder and is not published, so the manifests show the flow but would not start a pod. The rules are static text checks that catch common mistakes, not a full parser of Groovy.

Contributing: see [CONTRIBUTING.md](CONTRIBUTING.md). Good first issues are labelled.

MIT licensed.
