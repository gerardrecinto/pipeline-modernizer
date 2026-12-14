# Target design and decisions

```
developer -> PR -> CI (build, test, scan, image) -> registry
                          |                            |
                    Jenkins controller          image tag bump (git commit)
                    (no builds, JCasC)                 |
                          |                        Argo CD (pull)
                 ephemeral Kubernetes agents           |
                                              dev -> staging -> prod (manual sync)
```

## Decisions

| Decision | Alternative | Why this | What it costs | Flip when |
|---|---|---|---|---|
| Keep Jenkins for CI and modernize it | Move everything to GitHub Actions, Azure Pipelines or Cloud Build | Hundreds of existing pipelines and plugins; a rewrite stops feature work for months | Controller upkeep, plugin churn, security patching | Most repos already live on a platform that has native runners, and the Jenkins-specific logic is small |
| Controller as code (JCasC, plugins.txt, image) | Click-configured controller | Rebuild from git in minutes, review config changes, no snowflake | Learning JCasC syntax, some settings only exist in the UI | Never for a team of more than one |
| Ephemeral Kubernetes agents, controller with zero executors | Static VMs | Clean state per build, scale to zero, one image per toolchain | Pod start adds 10 to 30 seconds, caches need a plan (a shared volume or a proxy) | Builds under a minute and cache-heavy, where a warm VM wins |
| Shared library with one `javaServicePipeline` step | Copy a template Jenkinsfile | One fix reaches every service; policy (timeouts, retention) is not optional | Library bugs hit everyone, so it needs tests and versioned releases | A team needs something the step cannot express, then let it drop to a plain pipeline |
| Argo CD pull deploys, CI only commits a tag | Jenkins `kubectl apply` | CI holds no cluster credentials; git is the audit trail; drift is visible and healed | An extra repo or path, delay of a sync interval, rollbacks are reverts | A single VM deploy with no Kubernetes |
| Auto sync dev and staging, manual sync prod | Auto everywhere | A person sees prod change; the approval is the click | Slower prod, someone must be on hand | Strong progressive delivery and alerting make a human gate a bottleneck |
| Trunk-based, short branches, release branches only for hotfix | Long-lived release branches | Small merges, fewer conflicts, one artifact promoted through environments | Needs feature flags and a fast, trusted test suite | Several versions are supported in the field at once |

All rows are design choices. The Jenkins library, the Argo CD manifests and the JCasC file in this repo have not run against a live controller or cluster.

## Migration in phases
1. **Measure and stop the bleeding (week 1).** Assess, metrics, fix the top shared mistake in one library change.
2. **Controller as code (weeks 2 to 3).** Build the image from `jenkins/`, restore into a test controller, cut over.
3. **Library adoption (weeks 3 to 8).** Move services one at a time, biggest pain first. Each is a three-line Jenkinsfile.
4. **Deploy by pull (weeks 6 to 10).** Argo CD for one service, then the rest. Remove cluster credentials from Jenkins last.
5. **Observe.** `pipelinectl metrics` weekly per team. Success rate, p95 duration and recovery time are the three that matter.

## Same pipeline in four tools
`examples/modern/` has the Java build and test in Jenkins (via the library), GitHub Actions, Azure Pipelines and Cloud Build. They exist to show the concepts line up:

| Concept | Jenkins | GitHub Actions | Azure Pipelines | Cloud Build |
|---|---|---|---|---|
| Run definition | Jenkinsfile | workflow YAML | azure-pipelines.yml | cloudbuild.yaml |
| Where it runs | agent, Kubernetes pod | runs-on | pool | worker pool, builder images |
| Time limit | `options { timeout }` | `timeout-minutes` | `timeoutInMinutes` | `timeout` |
| Reuse | shared library | reusable workflow, composite action | template | substitutions, separate files |
| Least privilege | credentials binding | `permissions:` | service connection | `serviceAccount` |
| Cancel superseded runs | `disableConcurrentBuilds(abortPrevious)` | `concurrency` | `batch` triggers | not built in |

## Dagger: the pipeline as code you can run anywhere
`dagger/` holds the same checks (Maven verify, pipelinectl tests, assess) as a Dagger module. The CI file only installs the engine and calls `dagger call check`. Everything else is a container, so a laptop and the runner execute the same steps.

| Concept | Dagger |
|---|---|
| Run definition | Go functions in `dagger/main.go`, called with `dagger call` |
| Where it runs | containers on any Docker engine; CI just hosts the engine |
| Reuse | functions call functions; the module can be installed from another repo |
| Caching | `CacheVolume` for `~/.m2` and pip, plus automatic layer caching (a repeat `check` took 1 second here) |
| Parallelism | `check` runs verify, test and assess at once |

Trade-off: logic moves out of YAML into Go, which makes it testable and portable but adds a language and an engine to learn and run. Jenkins and Actions keep their job: triggers, secrets, approvals and the runner. Flip to plain YAML for a repo with one build step and no local-run need.

Verified: `dagger call check` passes on v0.21.12 with Docker, and fails when a Java test is broken. The GitHub Actions job `dagger` passed on the pull request that added it.
