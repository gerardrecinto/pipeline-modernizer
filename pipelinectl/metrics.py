"""Delivery metrics from a build history: Jenkins `api/json?tree=builds[number,result,timestamp,duration]`
or any list of {result, timestamp (ms), duration (ms)}."""
import json
import random


def _pct(sorted_vals, p):
    if not sorted_vals:
        return 0
    k = min(len(sorted_vals) - 1, int(round(p / 100.0 * (len(sorted_vals) - 1))))
    return sorted_vals[k]


def compute(builds):
    builds = sorted((b for b in builds if b.get("result")), key=lambda b: b["timestamp"])
    if not builds:
        return {"builds": 0}
    ok = [b for b in builds if b["result"] == "SUCCESS"]
    failed = [b for b in builds if b["result"] in ("FAILURE", "UNSTABLE")]
    durations = sorted(b["duration"] / 60000.0 for b in ok)
    days = max((builds[-1]["timestamp"] - builds[0]["timestamp"]) / 86400000.0, 1e-9)

    # time to recover: first failure of a streak to the next success
    recoveries, broke = [], None
    for b in builds:
        if b["result"] == "SUCCESS":
            if broke is not None:
                recoveries.append((b["timestamp"] - broke) / 60000.0)
                broke = None
        elif broke is None:
            broke = b["timestamp"]
    recoveries.sort()
    # a fail directly followed by a success with no new commit is not knowable here, so call it a retry pass
    retried = sum(1 for a, b in zip(builds, builds[1:]) if a["result"] == "FAILURE" and b["result"] == "SUCCESS" and (b["timestamp"] - a["timestamp"]) < 30 * 60000)
    return {
        "builds": len(builds),
        "success_rate": round(len(ok) / len(builds), 3),
        "change_failure_rate": round(len(failed) / len(builds), 3),
        "builds_per_day": round(len(builds) / days, 1),
        "duration_min_p50": round(_pct(durations, 50), 1),
        "duration_min_p95": round(_pct(durations, 95), 1),
        "mttr_min_p50": round(_pct(recoveries, 50), 1),
        "mttr_min_p95": round(_pct(recoveries, 95), 1),
        "fail_then_pass_within_30min": retried,
    }


PROM = [
    ("success_rate", "pipeline_success_ratio", "Share of builds that succeeded."),
    ("change_failure_rate", "pipeline_change_failure_ratio", "Share of builds that failed or were unstable."),
    ("builds_per_day", "pipeline_builds_per_day", "Builds per day over the window."),
    ("duration_min_p50", "pipeline_duration_p50_seconds", "Median duration of successful builds."),
    ("duration_min_p95", "pipeline_duration_p95_seconds", "95th percentile duration of successful builds."),
    ("mttr_min_p50", "pipeline_recovery_p50_seconds", "Median time from first failure to next success."),
    ("mttr_min_p95", "pipeline_recovery_p95_seconds", "95th percentile time from first failure to next success."),
]


def to_prometheus(m, pipeline="default"):
    """Prometheus text exposition format, for the node_exporter textfile collector or a Pushgateway."""
    if not m.get("builds"):
        return ""
    label = '{pipeline="%s"}' % pipeline.replace("\\", "\\\\").replace('"', '\\"')
    lines = []
    for key, name, help_text in PROM:
        lines += [f"# HELP {name} {help_text}", f"# TYPE {name} gauge", f"{name}{label} {round(m[key] * 60, 1) if name.endswith('_seconds') else m[key]}"]
    lines += ["# HELP pipeline_builds Builds in the window.", "# TYPE pipeline_builds gauge", f"pipeline_builds{label} {m['builds']}"]
    return "\n".join(lines) + "\n"


def sample(seed=3, days=30, per_day=12):
    """Synthetic history: duration creeps up after day 15 (a slow dependency), failures cluster."""
    rng = random.Random(seed)
    t0 = 1_760_000_000_000
    out, n = [], 0
    broken = False
    for d in range(days):
        for i in range(per_day):
            n += 1
            ts = t0 + d * 86400000 + i * 2 * 3600000 + rng.randrange(0, 600000)
            base = 8 if d < 15 else 14
            dur = int((base + rng.random() * 3) * 60000)
            if broken:
                result = "SUCCESS" if rng.random() < 0.6 else "FAILURE"
                broken = result == "FAILURE"
            else:
                broken = rng.random() < 0.05
                result = "FAILURE" if broken else "SUCCESS"
            out.append({"number": n, "result": result, "timestamp": ts, "duration": dur})
    return out


def load(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data["builds"] if isinstance(data, dict) else data
