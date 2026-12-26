"""Synthetic cross-repository demo: review is not an authorization grant."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent_workplan import plan


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Supply the path to a trusted Skill Manifest Preflight checkout's preflight.py")
    checker = Path(sys.argv[1]).resolve(strict=True)
    manifest = {
        "name":"fictional-worker", "version":"1.0.0",
        "source":"https://example.org/fictional", "sha256":"a"*64,
        "capabilities":["read_workspace","shell_execute"],
    }
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"manifest.json"
        path.write_text(json.dumps(manifest),encoding="utf-8")
        result=subprocess.run([sys.executable,str(checker),str(path)],
                              capture_output=True,text=True,check=True,timeout=15)
        review=json.loads(result.stdout)
    assert review["decision"]=="ELEVATED_REVIEW_REQUIRED"
    assert review["authorization_granted"] is False
    snapshot={
        "tasks":[
            {"id":"inspect","depends_on":[],"requires":["read_workspace"],"cost":1},
            {"id":"execute","depends_on":[],"requires":["shell_execute"],"cost":1},
        ],
        "workers":[{"id":"worker","capabilities":manifest["capabilities"],"slots":2}],
        "accepted":[],"terminal":[],"running":{},"remaining_budget":2,
        # Simulated independent supervisor ceiling, never derived from review output.
        "capability_ceiling":{"worker":["read_workspace"]},
    }
    proposed=plan(snapshot)
    assert proposed["expected_task_ids"]==["inspect"]
    assert proposed["blocked"]=={"execute":"CAPABILITY_CEILING"}
    assert proposed["authorization_granted"] is False
    print(json.dumps({"preflight_exit":result.returncode,"metadata_review":review,
                      "proposed_wave":proposed,"synthetic":True},indent=2))


if __name__=="__main__":
    main()
