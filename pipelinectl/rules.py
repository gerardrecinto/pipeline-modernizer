"""Assessment rules. Each finding: (rule id, severity, line, message, fix). Static checks only."""
import re

import yaml

HIGH, MEDIUM, LOW = "high", "medium", "low"
SECRET = re.compile(r"""(password|passwd|token|secret|api[_-]?key)\s*[:=]\s*(?!credentials\b|secrets\b|env\b|\$|true\b|false\b)['"]?[^'"\s$()]{8,}""", re.I)
PIPE_TO_SHELL = re.compile(r"curl[^\n|]*\|\s*(sudo\s+)?(ba)?sh\b")
LATEST = re.compile(r"""['" ]([\w./-]+):latest\b""")


def _line(text, pattern, flags=0):
    m = re.search(pattern, text, flags)
    return text.count("\n", 0, m.start()) + 1 if m else 1


def _find(text, rx):
    m = rx.search(text)
    return text.count("\n", 0, m.start()) + 1 if m else None


def jenkins(text):
    out = []
    uses_library = bool(re.search(r"@Library\s*\(", text))
    declarative = "pipeline {" in text or re.search(r"^\s*pipeline\s*\{", text, re.M)
    scripted = bool(re.search(r"^\s*node\s*(\(|\{)", text, re.M)) and not declarative

    if re.search(r"agent\s+any\b", text):
        out.append(("J001", MEDIUM, _line(text, r"agent\s+any\b"), "agent any: builds land on whichever executor is free, so results depend on the machine",
                    "Use a labelled agent or a Kubernetes pod template with a pinned image."))
    if scripted:
        out.append(("J007", LOW, _line(text, r"node\s*[({]"), "scripted pipeline", "Move to declarative, or to a shared library step, so structure can be checked."))
    if declarative and not uses_library:
        if "timeout(" not in text:
            out.append(("J002", MEDIUM, 1, "no timeout: a hung build holds an executor until someone notices", "options { timeout(time: 30, unit: 'MINUTES') }"))
        if "buildDiscarder" not in text and "logRotator" not in text:
            out.append(("J003", LOW, 1, "no build retention: history and workspaces grow until the disk fills", "options { buildDiscarder(logRotator(numToKeepStr: '30')) }"))
        if re.search(r"deploy", text, re.I) and "disableConcurrentBuilds" not in text:
            out.append(("J004", MEDIUM, 1, "deploy pipeline can run twice at once", "options { disableConcurrentBuilds() }"))
        if not re.search(r"^\s*post\s*\{", text, re.M):
            out.append(("J009", LOW, 1, "no post block: no cleanup, no failure notification", "post { always { cleanWs() } failure { ... } }"))
    if not uses_library and len(text.splitlines()) > 80:
        out.append(("J010", MEDIUM, 1, "long Jenkinsfile with no shared library: every team copies and drifts", "Move common stages into vars/ in a shared library."))
    ln = _find(text, SECRET)
    if ln:
        out.append(("J005", HIGH, ln, "credential written in the Jenkinsfile", "Use credentials('id') or withCredentials, backed by the Jenkins credential store or an external secret manager."))
    ln = _find(text, PIPE_TO_SHELL)
    if ln:
        out.append(("J006", HIGH, ln, "pipes a download into a shell", "Download, verify a checksum, then run. Better: bake the tool into the agent image."))
    if re.search(r"docker\s+login[^\n]*\s-p\s", text):
        out.append(("J012", HIGH, _line(text, r"docker\s+login"), "docker login with the password on the command line", "Use --password-stdin with withCredentials."))
    ln = _find(text, LATEST)
    if ln:
        out.append(("J008", MEDIUM, ln, "image pinned to :latest: the build changes when the image does", "Pin a version tag or a digest."))
    ln = _find(text, re.compile(r"\bmvn\s+(?!.*(-B|--batch-mode))"))
    if ln:
        out.append(("J011", LOW, ln, "mvn without --batch-mode: progress bars flood the log", "mvn -B ..."))
    return out


def _load(text):
    try:
        return yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return None


def _walk_steps(workflow):
    for job_id, job in (workflow.get("jobs") or {}).items():
        for step in (job or {}).get("steps") or []:
            yield job_id, job, step


def github(text):
    out = []
    wf = _load(text)
    if not isinstance(wf, dict):
        return [("G000", HIGH, 1, "workflow is not valid YAML", "Fix the syntax.")]
    # PyYAML reads the key `on` as True
    triggers = wf.get("on", wf.get(True)) or {}
    trigger_names = set(triggers) if isinstance(triggers, (dict, list)) else {triggers}

    for _, _, step in _walk_steps(wf):
        use = step.get("uses", "")
        if use and not use.startswith("./") and not use.startswith("docker://") and not re.search(r"@[0-9a-f]{40}$", use):
            out.append(("G001", MEDIUM, _line(text, re.escape(use)), f"{use} is not pinned to a commit SHA: a moved tag changes your build",
                        "Pin to the full commit SHA and let Dependabot bump it."))
    if "permissions" not in wf and not any("permissions" in (j or {}) for j in (wf.get("jobs") or {}).values()):
        out.append(("G002", MEDIUM, 1, "no permissions block: the token gets the repository default, often write", "permissions: contents: read, then widen per job."))
    if trigger_names & {"push", "pull_request"} and "concurrency" not in wf:
        out.append(("G003", LOW, 1, "no concurrency group: superseded runs keep burning minutes", "concurrency: group: ${{ github.workflow }}-${{ github.ref }} with cancel-in-progress."))
    for job_id, job in (wf.get("jobs") or {}).items():
        if "timeout-minutes" not in (job or {}) and "uses" not in (job or {}):  # a reusable workflow call sets its own
            out.append(("G004", MEDIUM, _line(text, re.escape(job_id) + r":"), f"job {job_id} has no timeout-minutes (default is 360)", "timeout-minutes: 20"))
    if "pull_request_target" in trigger_names:
        for _, _, step in _walk_steps(wf):
            ref = str((step.get("with") or {}).get("ref", ""))
            if "pull_request.head" in ref:
                out.append(("G005", HIGH, _line(text, "pull_request_target"), "pull_request_target checks out the PR head: untrusted code runs with repository secrets",
                            "Use pull_request, or keep the privileged job away from the PR code."))
    for _, _, step in _walk_steps(wf):
        run = str(step.get("run", ""))
        if re.search(r"\$\{\{\s*github\.event\.[\w.]*(title|body|message|name|ref|label)\b", run):
            out.append(("G007", HIGH, _line(text, r"github\.event\."), "event field interpolated into a shell command: script injection",
                        "Pass it through env: and read it as a shell variable."))
        if SECRET.search(run) or PIPE_TO_SHELL.search(run):
            out.append(("G008", HIGH, _line(text, re.escape(run.splitlines()[0]) if run.strip() else "run:"), "secret literal or pipe to shell in a run step", "Use secrets and verified downloads."))
    uses_setup = any(re.match(r"actions/setup-(java|node|python|go)", step.get("uses", "")) for _, _, step in _walk_steps(wf))
    cached = any("cache" in (step.get("with") or {}) or step.get("uses", "").startswith("actions/cache") for _, _, step in _walk_steps(wf))
    if uses_setup and not cached:
        out.append(("G006", LOW, 1, "language toolchain set up with no dependency cache", "cache: maven (or npm, pip) on the setup action."))
    return out


def azure(text):
    out = []
    doc = _load(text)
    if not isinstance(doc, dict):
        return [("A000", HIGH, 1, "pipeline is not valid YAML", "Fix the syntax.")]
    if re.search(r"vmImage:\s*['\"]?\S*latest", text):
        out.append(("A001", MEDIUM, _line(text, r"vmImage:"), "vmImage is a -latest alias: the OS under your build changes without a commit", "Pin ubuntu-24.04 (or the version you test on)."))
    if PIPE_TO_SHELL.search(text):
        out.append(("A002", HIGH, _find(text, PIPE_TO_SHELL), "pipes a download into a shell", "Verify a checksum, or bake the tool into the agent image."))
    if "timeoutInMinutes" not in text:
        out.append(("A003", LOW, 1, "no timeoutInMinutes on any job", "timeoutInMinutes: 30"))
    ln = _find(text, SECRET)
    if ln:
        out.append(("A004", HIGH, ln, "credential written in the pipeline", "Use a variable group linked to Key Vault, or a service connection."))
    if "trigger" not in doc and "pr" not in doc and "schedules" not in doc:
        out.append(("A005", LOW, 1, "no trigger or pr section: the default triggers on every branch push", "trigger: branches: include: [main]"))
    return out


def cloudbuild(text):
    out = []
    doc = _load(text)
    if not isinstance(doc, dict):
        return [("C000", HIGH, 1, "cloudbuild file is not valid YAML", "Fix the syntax.")]
    if "timeout" not in doc:
        out.append(("C001", MEDIUM, 1, "no timeout: a stuck build runs to the service default and holds quota the whole time", "timeout: 1200s"))
    for step in doc.get("steps") or []:
        name = str(step.get("name", ""))
        untagged = ":" not in name.split("/")[-1] and "@sha256" not in name and not name.startswith("gcr.io/cloud-builders/")
        if name.endswith(":latest") or untagged:
            out.append(("C002", MEDIUM, _line(text, re.escape(name)), f"builder {name} has no pinned version", "Pin a tag or digest."))
    if "serviceAccount" not in doc:
        out.append(("C003", MEDIUM, 1, "no serviceAccount: builds run as the default Cloud Build account, which is broadly privileged", "serviceAccount: projects/PROJECT/serviceAccounts/SA_EMAIL with only what the build needs."))
    opts = doc.get("options") or {}
    if "logging" not in opts and "logsBucket" not in doc:
        out.append(("C004", LOW, 1, "no logging option: with a custom service account the build fails or logs are scattered", "options: logging: CLOUD_LOGGING_ONLY"))
    ln = _find(text, SECRET)
    if ln:
        out.append(("C005", HIGH, ln, "credential written in the build file", "Use availableSecrets with Secret Manager."))
    return out


def _gl_jobs(doc):
    return {k: v for k, v in doc.items() if isinstance(v, dict) and ("script" in v or "trigger" in v) and not k.startswith(".")}


def gitlab(text):
    out = []
    doc = _load(text)
    if not isinstance(doc, dict):
        return [("L000", HIGH, 1, "pipeline is not valid YAML", "Fix the syntax.")]
    jobs = _gl_jobs(doc)
    default = doc.get("default") or {}
    images = [doc.get("image"), default.get("image")] + [j.get("image") for j in jobs.values()]
    for img in images:
        name = img.get("name") if isinstance(img, dict) else img
        if isinstance(name, str) and "@sha256" not in name and (name.endswith(":latest") or ":" not in name.split("/")[-1]):
            out.append(("L001", MEDIUM, _line(text, re.escape(name)), f"image {name} is not pinned: the build changes when the image does", "Pin a version tag or a digest."))
    if jobs and "timeout" not in default and any("timeout" not in j for j in jobs.values()):
        out.append(("L002", MEDIUM, 1, "a job has no timeout: it runs to the runner default (60 minutes unless changed)", "default: timeout: 20m"))
    ln = _find(text, SECRET)
    if ln:
        out.append(("L003", HIGH, ln, "credential written in the pipeline file", "Use masked, protected CI/CD variables or an external secret manager."))
    ln = _find(text, PIPE_TO_SHELL)
    if ln:
        out.append(("L004", HIGH, ln, "pipes a download into a shell", "Verify a checksum, or bake the tool into the job image."))
    if jobs and not any(j.get("interruptible") for j in jobs.values()) and "interruptible" not in default:
        out.append(("L005", LOW, 1, "no interruptible jobs: superseded pipelines keep running", "default: interruptible: true, and set false on deploy jobs."))
    if re.search(r"\bmvn\b|\bnpm\b|\bpip\b", text) and "cache" not in text:
        out.append(("L006", LOW, 1, "dependency tool used with no cache", "cache: key: files: [pom.xml] paths: [.m2/repository]"))
    return out


RULES = {"jenkins": jenkins, "github": github, "azure": azure, "cloudbuild": cloudbuild, "gitlab": gitlab}
WEIGHT = {HIGH: 10, MEDIUM: 4, LOW: 1}
