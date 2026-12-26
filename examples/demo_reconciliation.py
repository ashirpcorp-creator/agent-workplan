"""Synthetic two-wave supervisor demonstration; no AI, network or task execution."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

def require(condition,message):
    if not condition:
        raise RuntimeError(message)

def invoke(script,*args):
    result=subprocess.run([sys.executable,str(script),*map(str,args)],capture_output=True,text=True,check=False)
    return result.returncode,json.loads(result.stdout)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt_checker",type=Path,help="Path to trusted local Receipt Check implementation")
    args=parser.parse_args()
    receipt=args.receipt_checker.resolve(strict=True)
    planner=Path(__file__).resolve().parents[1]/"agent_workplan.py"
    original=json.loads((planner.parent/"example.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        state=root/"state.json"
        state.write_text(json.dumps(original),encoding="utf-8")
        rc,wave=invoke(planner,state)
        require(rc==0 and wave["expected_task_ids"]==["evaluate","inspect"],"Unexpected initial wave")
        expected=root/"expected.json"
        rc,ids=invoke(planner,state,"--expected-only")
        require(rc==0 and ids==wave["expected_task_ids"],"Expected export mismatch")
        expected.write_text(json.dumps(ids),encoding="utf-8")
        artifacts=root/"artifacts";artifacts.mkdir()
        artifact=artifacts/"evaluate.txt";original_bytes=b"synthetic reviewed artifact"
        artifact.write_bytes(original_bytes)
        manifest=root/"manifest.json";manifest.write_text(json.dumps({"evaluate":"evaluate.txt"}),encoding="utf-8")
        ledger=root/"receipts.jsonl"
        rows=[{"task_id":"evaluate","attempt":1,"status":"accepted","sha256":hashlib.sha256(original_bytes).hexdigest()},
              {"task_id":"inspect","attempt":1,"status":"uncertain","sha256":hashlib.sha256(b"synthetic unresolved marker").hexdigest()}]
        ledger.write_text("\n".join(map(json.dumps,rows))+"\n",encoding="utf-8")
        ledger_before=ledger.read_bytes()
        audit_args=[ledger,"--expected",expected,"--artifact-root",artifacts,"--artifact-manifest",manifest]
        rc,checked=invoke(receipt,*audit_args)
        require(rc==0 and checked["coverage"]["status"]=="MATCH" and checked["accepted"]==1 and checked["uncertain"]==1 and checked["artifact_verification"]["status"]=="MATCH","Coverage or acceptance mismatch")
        ledger.write_text(json.dumps(rows[0])+"\n",encoding="utf-8")
        rc,missing=invoke(receipt,*audit_args)
        require(rc!=0 and missing["coverage"]["status"]=="MISMATCH" and missing["accepted"]==0,"Missing receipt was not rejected")
        ledger.write_bytes(ledger_before)
        artifact.write_bytes(b"changed bytes")
        rc,changed=invoke(receipt,*audit_args)
        require(rc!=0 and changed["artifact_verification"]["status"]=="MISMATCH" and changed["accepted"]==0,"Changed artifact was not rejected")
        artifact.write_bytes(original_bytes)
        original["accepted"]=["evaluate"]
        original["remaining_budget"]=2
        state.write_text(json.dumps(original),encoding="utf-8")
        rc,naive=invoke(planner,state)
        require(rc==0 and "inspect" in naive["expected_task_ids"],"Naive snapshot did not illustrate missing-state risk")
        original["uncertain"]=["inspect"]
        state.write_text(json.dumps(original),encoding="utf-8")
        rc,held=invoke(planner,state)
        require(rc==0 and held["expected_task_ids"]==[] and held["blocked"]=={"inspect":"WAIT_RECONCILIATION","report":"WAIT_RECONCILIATION"},"Uncertain task was not held")
        # Simulate a separate human-reviewed reconciliation. The old receipt stays immutable.
        original["uncertain"]=[]
        original["accepted"]=["evaluate","inspect"]
        state.write_text(json.dumps(original),encoding="utf-8")
        rc,final=invoke(planner,state)
        require(rc==0 and final["expected_task_ids"]==["report"] and ledger.read_bytes()==ledger_before,"Reconciled state or immutable receipt failed")
        print(json.dumps({"synthetic":True,"initial_wave":ids,"coverage":checked["coverage"],"accepted":checked["accepted"],"uncertain":checked["uncertain"],"missing_receipt_rejected":True,"changed_artifact_rejected":True,"naive_would_reassign":naive["expected_task_ids"],"held_before_reconciliation":held["blocked"],"proposed_after_manual_reconciliation":final["expected_task_ids"],"original_receipts_unchanged":True,"agent_execution":False},indent=2))
if __name__=="__main__":
    main()
