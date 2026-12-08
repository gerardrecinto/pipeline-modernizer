# Assessing an existing CI/CD estate

Goal: in a week, a ranked list of what to fix, backed by numbers, that the platform and app teams agree with.

## 1. Inventory (hours)
```
python3 -m pipelinectl assess path/to/checkouts      # every Jenkinsfile, workflow, azure-pipelines.yml, cloudbuild.yaml
```
Gives findings per file with a fix and a 0 to 100 score. Read it as a count of copies of the same mistake, not a grade: forty Jenkinsfiles with `agent any` is one shared-library change.

## 2. Measure (a day)
Pull the build history from Jenkins and compute the numbers:
```
curl -s -u "$USER:$TOKEN" "$JENKINS/job/<job>/api/json?tree=builds[number,result,timestamp,duration]{0,500}" > builds.json
python3 -m pipelinectl metrics builds.json
```
Success rate, change failure rate, duration p50 and p95, and time to recover. A p95 far above the p50 means queueing or a flaky dependency, not slow code. Do this for the five busiest jobs and the five most complained about.

## 3. Ask (a day)
- What is the slowest thing in your day that CI touches?
- When did a pipeline last fail for a reason that was not your code? What was it?
- Who can change the pipeline, and how do you find out it changed?
- How does a hotfix get to production, and how long did the last one take?
- Which pipeline would you be afraid to touch?

## 4. Whiteboard (an afternoon)
Draw current state with the teams: commit, build, test, artifact, deploy, where state lives, who owns each box. Mark each box with its measured time and failure rate. Then draw the target (see DESIGN.md) and mark what moves first.

## 5. Output
One page per finding: symptom, measured impact, cause, fix, effort, risk, who owns it. Order by impact over effort. The first item must be shippable in a week so the teams see a result.
