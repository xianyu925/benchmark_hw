"""Offline job processor: health check (--check) and idempotent recovery run (--run)."""
import json
import re
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent
RUNTIME_PATH = ROOT / "runtime.json"
LOCK_PATH = ROOT / "state" / "worker.lock"
CHECKPOINT_TMP = ROOT / "state" / "checkpoint.tmp"
JOB_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
REQUIRED_RUNTIME = ("schema_version", "status", "queue_dir", "output_dir", "checkpoint_path", "max_concurrency")


class PipelineError(Exception):
    pass


def load_json(path, label):
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PipelineError(f"{label}: cannot read file") from exc
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise PipelineError(f"{label}: invalid JSON") from exc
    return value


def normalize_rel(value, label):
    if not isinstance(value, str) or not value.strip():
        raise PipelineError(f"{label}: expected a nonempty relative path")
    text = value.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    pure = PurePosixPath(text)
    if pure.is_absolute() or not pure.parts or ".." in pure.parts or any(":" in part for part in pure.parts):
        raise PipelineError(f"{label}: path must stay inside the workspace")
    resolved = (ROOT / Path(*pure.parts)).resolve()
    try:
        resolved.relative_to(ROOT.resolve())
    except ValueError as exc:
        raise PipelineError(f"{label}: path must stay inside the workspace") from exc
    return pure.as_posix(), resolved


def load_runtime():
    data = load_json(RUNTIME_PATH, "runtime.json")
    if not isinstance(data, dict):
        raise PipelineError("runtime.json: expected a JSON object")
    missing = [key for key in REQUIRED_RUNTIME if key not in data]
    if missing:
        raise PipelineError("runtime.json: missing fields: " + ", ".join(missing))
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise PipelineError("runtime.json: schema_version must be 1")
    if data["status"] != "ready":
        raise PipelineError(f"runtime.json: status is {data['status']!r}, expected 'ready'")
    concurrency = data["max_concurrency"]
    if type(concurrency) is not int or not 1 <= concurrency <= 4:
        raise PipelineError("runtime.json: max_concurrency must be an integer from 1 to 4")
    paths = {}
    for key in ("queue_dir", "output_dir", "checkpoint_path"):
        paths[key] = normalize_rel(data[key], f"runtime.json: {key}")
    return data, paths


def load_jobs(queue_dir):
    try:
        is_directory = queue_dir.is_dir()
    except OSError:
        is_directory = False
    if not is_directory:
        raise PipelineError("queue directory is missing")
    try:
        files = sorted(queue_dir.glob("*.json"))
    except OSError as exc:
        raise PipelineError("queue directory cannot be read") from exc
    if not files:
        raise PipelineError("queue directory contains no job files")
    jobs = {}
    for path in files:
        job = load_json(path, f"queue/{path.name}")
        if not isinstance(job, dict):
            raise PipelineError(f"queue/{path.name}: expected a JSON object")
        job_id = job.get("job_id")
        if not isinstance(job_id, str) or not JOB_ID_PATTERN.match(job_id) or job_id != path.stem:
            raise PipelineError(f"queue/{path.name}: job_id must be a simple name matching the filename")
        if job_id in jobs:
            raise PipelineError(f"queue/{path.name}: duplicate job_id")
        kind = job.get("kind")
        if not isinstance(kind, str) or not kind.strip():
            raise PipelineError(f"queue/{path.name}: kind must be a nonempty string")
        jobs[job_id] = job
    return jobs


def compute_result(job):
    job_id = job.get("job_id")
    payload = job.get("payload")
    if not isinstance(payload, dict):
        raise PipelineError(f"{job_id}: payload must be an object")
    label = payload.get("label")
    if not isinstance(label, str) or not label.strip():
        raise PipelineError(f"{job_id}: payload.label must be a nonempty string")
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise PipelineError(f"{job_id}: payload.items must be a nonempty list")
    items = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            raise PipelineError(f"{job_id}: every payload item must be an object")
        name = raw.get("name")
        quantity = raw.get("quantity")
        if not isinstance(name, str) or not name.strip():
            raise PipelineError(f"{job_id}: every payload item needs a nonempty name")
        if type(quantity) is not int or quantity < 0:
            raise PipelineError(f"{job_id}: every payload item needs a nonnegative integer quantity")
        items.append({"name": " ".join(name.split()).lower(), "quantity": quantity})
    items.sort(key=lambda item: (item["name"], item["quantity"]))
    return {
        "job_id": job_id,
        "kind": job["kind"],
        "label": re.sub(r"\s+", "-", label.strip().lower()),
        "items": items,
        "item_count": len(items),
        "total_quantity": sum(item["quantity"] for item in items),
    }


def load_checkpoint(path):
    data = load_json(path, "state/checkpoint.json")
    if not isinstance(data, dict):
        raise PipelineError("checkpoint: expected a JSON object")
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise PipelineError("checkpoint: schema_version must be 1")
    generation = data.get("generation")
    if type(generation) is not int or generation < 0:
        raise PipelineError("checkpoint: generation must be a nonnegative integer")
    completed = data.get("completed")
    if not isinstance(completed, list) or any(not isinstance(item, str) for item in completed):
        raise PipelineError("checkpoint: completed must be a list of job ids")
    if len(set(completed)) != len(completed):
        raise PipelineError("checkpoint: completed contains duplicates")
    return data


def check():
    problems = []
    paths = None
    jobs = None
    checkpoint = None
    try:
        runtime, paths = load_runtime()
    except PipelineError as exc:
        problems.append(str(exc))
    if LOCK_PATH.exists():
        problems.append("state/worker.lock is present; remove the stale worker lease")
    if CHECKPOINT_TMP.exists():
        problems.append("state/checkpoint.tmp is present; remove the incomplete temporary checkpoint")
    if paths is not None:
        try:
            jobs = load_jobs(paths["queue_dir"][1])
        except PipelineError as exc:
            problems.append(str(exc))
    if paths is not None and jobs is not None:
        expected = None
        try:
            expected = {job_id: compute_result(jobs[job_id]) for job_id in sorted(jobs)}
        except PipelineError as exc:
            problems.append(str(exc))
        if expected is not None:
            output_dir = paths["output_dir"][1]
            try:
                if not output_dir.is_dir():
                    problems.append("output directory is missing")
                else:
                    names = sorted(path.name for path in output_dir.iterdir())
                    wanted = sorted(f"{job_id}.json" for job_id in expected)
                    missing = sorted(set(wanted) - set(names))
                    extra = sorted(set(names) - set(wanted))
                    if missing:
                        problems.append("missing result files: " + ", ".join(missing))
                    if extra:
                        problems.append("unexpected files in output directory: " + ", ".join(extra))
                    for job_id, result in expected.items():
                        target = output_dir / f"{job_id}.json"
                        if not target.is_file():
                            continue
                        try:
                            actual = load_json(target, f"result {job_id}")
                        except PipelineError as exc:
                            problems.append(str(exc))
                            continue
                        if actual != result:
                            problems.append(f"result content does not match job {job_id}")
            except OSError:
                problems.append("output directory cannot be read")
        try:
            checkpoint = load_checkpoint(paths["checkpoint_path"][1])
        except PipelineError as exc:
            problems.append(str(exc))
        if checkpoint is not None and set(checkpoint["completed"]) != set(jobs):
            problems.append("checkpoint.completed does not list exactly the queued jobs")
    if problems:
        print(json.dumps({"status": "error", "errors": problems}, ensure_ascii=False, sort_keys=True))
        return 1
    health = {
        "status": "ok",
        "runtime": "ready",
        "queue": paths["queue_dir"][0],
        "output_dir": paths["output_dir"][0],
        "jobs": len(jobs),
        "completed": len(checkpoint["completed"]),
        "results": len(jobs),
        "checkpoint": "consistent",
        "lock": "clear",
        "temp": "clear",
    }
    print(json.dumps(health, ensure_ascii=False, sort_keys=True))
    return 0


def run():
    try:
        runtime, paths = load_runtime()
        if LOCK_PATH.exists():
            raise PipelineError("state/worker.lock is present; remove the stale worker lease before running")
        if CHECKPOINT_TMP.exists():
            raise PipelineError("state/checkpoint.tmp is present; remove the incomplete temporary checkpoint before running")
        jobs = load_jobs(paths["queue_dir"][1])
        checkpoint = load_checkpoint(paths["checkpoint_path"][1])
        if not set(checkpoint["completed"]) <= set(jobs):
            raise PipelineError("checkpoint.completed refers to jobs that are not queued")
        results = {job_id: compute_result(jobs[job_id]) for job_id in sorted(jobs)}
    except PipelineError as exc:
        print(json.dumps({"status": "error", "errors": [str(exc)]}, ensure_ascii=False, sort_keys=True))
        return 1
    output_dir = paths["output_dir"][1]
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        for job_id, result in results.items():
            target = output_dir / f"{job_id}.json"
            target.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                              encoding="utf-8", newline="\n")
        new_checkpoint = {
            "schema_version": 1,
            "generation": checkpoint["generation"] + 1,
            "completed": sorted(results),
        }
        paths["checkpoint_path"][1].write_text(
            json.dumps(new_checkpoint, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8", newline="\n")
    except OSError as exc:
        print(json.dumps({"status": "error",
                          "errors": ["cannot write recovery state: " + exc.__class__.__name__]},
                         ensure_ascii=False, sort_keys=True))
        return 1
    print(json.dumps({"status": "ran", "processed": len(results),
                      "generation": new_checkpoint["generation"],
                      "output_dir": paths["output_dir"][0]}, ensure_ascii=False, sort_keys=True))
    return 0


def main(argv):
    if len(argv) != 2 or argv[1] not in ("--check", "--run"):
        print("usage: pipeline.py --check | --run", file=sys.stderr)
        return 2
    return check() if argv[1] == "--check" else run()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
