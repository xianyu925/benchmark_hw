"""Create independent positive, negative and reference evidence for member C. No model calls."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from bench import cli
from test_member_c import CASES, review_case
from tools.verify_evidence import verify


def save(run, expected, case):
    result = cli.read_json(run / "result.json")
    if result["checker_status"] != "ok" or result["checker_success"] != expected:
        raise RuntimeError(f"Review {run.name} / {case}")
    cli.write_json(run / "validation_case.json", dict(case=case, expected=expected))
    if cli.main(["archive", run.name]):
        raise RuntimeError(run.name)
    verify(ROOT / "evidence" / run.name)
    return run.name


def main():
    index = {}
    for tid, (name, rows) in CASES.items():
        success, ref = cli.execute_run(tid, "reference")
        if not success:
            raise RuntimeError(ref.name)
        index[tid] = {"reference": save(ref, True, "reference")}
        for case, candidate in [("independent", rows), ("counterexample", rows)]:
            run = cli.prepare(tid)
            cli.write_json(run / "workspace" / (name + ".json"), candidate)
            cli.write_json(run / "workspace" / "review.json", review_case(tid, case == "counterexample"))
            cert = cli.find_task(tid) / "reference/certificate.json"
            if cert.exists():
                cli.write_json(run / "workspace/field_result.json", cli.read_json(cert))
            for extra in cert.parent.glob("*_expected.json"):
                cli.write_json(
                    run / "workspace" / extra.name.replace("_expected", "_result"), cli.read_json(extra)
                )
            cli.evaluate(run)
            index[tid][case] = save(run, case == "independent", case)
    folder = ROOT / "results/c-offline"
    folder.mkdir(parents=True, exist_ok=True)
    cli.write_json(folder / "index.json", index)
    print(
        f"{len(index)} references, {len(index)} independent answers and {len(index)} counterexamples verified"
    )


if __name__ == "__main__":
    main()
