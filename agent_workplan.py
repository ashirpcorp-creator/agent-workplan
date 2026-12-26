"""Deterministic, offline next-wave planner for capability-scoped agent teams."""
import argparse
import json
from pathlib import Path
import re
from collections import Counter

IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
TOP = {"tasks", "workers", "accepted", "terminal", "running", "remaining_budget"}
TASK = {"id", "depends_on", "requires", "cost"}
WORKER = {"id", "capabilities", "slots"}

def invalid(reason):
    return {"status":"INVALID","reason":reason,"assignments":[],
            "expected_task_ids":[],"authorization_granted":False}

def ident(value):
    return isinstance(value,str) and IDENT.fullmatch(value) is not None

def labels(values):
    return isinstance(values,list) and all(ident(x) for x in values) and len(set(values))==len(values)

def integer(value,minimum=0):
    return type(value) is int and value>=minimum

def plan(spec):
    """Return a proposed wave, never dispatch tasks or infer permission."""
    if not isinstance(spec,dict) or not TOP<=set(spec)<=TOP|{"uncertain","capability_ceiling"}:
        return invalid("Input must contain exactly the documented top-level fields.")
    if not integer(spec["remaining_budget"]):
        return invalid("Remaining allocation budget must be a nonnegative integer.")
    tasks,workers={},{}
    if not isinstance(spec["tasks"],list) or not isinstance(spec["workers"],list):
        return invalid("Tasks and workers must be arrays.")
    for t in spec["tasks"]:
        if (not isinstance(t,dict) or set(t)!=TASK or not ident(t["id"])
            or not labels(t["depends_on"]) or not labels(t["requires"]) or not integer(t["cost"])):
            return invalid("Invalid task definition.")
        if t["id"] in tasks:
            return invalid("Duplicate task ID.")
        tasks[t["id"]]=t
    for w in spec["workers"]:
        if (not isinstance(w,dict) or set(w)!=WORKER or not ident(w["id"])
            or not labels(w["capabilities"]) or not integer(w["slots"],1)):
            return invalid("Invalid worker definition.")
        if w["id"] in workers:
            return invalid("Duplicate worker ID.")
        workers[w["id"]]=w
    declared={w:set(worker["capabilities"]) for w,worker in workers.items()}
    ceiling=spec.get("capability_ceiling",declared)
    if "capability_ceiling" in spec and (not isinstance(ceiling,dict) or set(ceiling)!=workers.keys() or any(not labels(v) for v in ceiling.values())):
        return invalid("Capability ceiling must contain exactly one valid label list per worker.")
    effective={w:declared[w]&set(ceiling[w]) for w in workers}
    if any(not set(t["depends_on"])<=tasks.keys() for t in tasks.values()):
        return invalid("Unknown task dependency.")
    order=[]
    todo=set(tasks)
    ordered=set()
    while todo:
        layer=sorted(t for t in todo if set(tasks[t]["depends_on"])<=ordered)
        if not layer:
            return invalid("Dependency graph contains a cycle.")
        order.extend(layer)
        ordered.update(layer)
        todo.difference_update(layer)
    if not labels(spec["accepted"]) or not labels(spec["terminal"]) or not labels(spec.get("uncertain",[])) or not isinstance(spec["running"],dict):
        return invalid("Invalid state.")
    accepted,terminal=set(spec["accepted"]),set(spec["terminal"])
    uncertain=set(spec.get("uncertain",[]))
    running=spec["running"]
    if any(not ident(t) or not ident(w) for t,w in running.items()):
        return invalid("Invalid running assignment.")
    rs=set(running)
    states=(accepted,terminal,rs,uncertain)
    if not set().union(*states)<=tasks.keys() or any(a&b for i,a in enumerate(states) for b in states[i+1:]):
        return invalid("Unknown or overlapping task states.")
    if any(not set(tasks[t]["depends_on"])<=accepted for t in accepted|rs|uncertain):
        return invalid("Accepted/running/uncertain task has unaccepted prerequisites.")
    load=Counter(running.values())
    for t,w in running.items():
        if w not in workers or load[w]>workers[w]["slots"] or not set(tasks[t]["requires"])<=set(workers[w]["capabilities"]):
            return invalid("Running assignment exceeds known worker capability or slots.")
        if not set(tasks[t]["requires"])<=effective[w]:
            return invalid("Running assignment conflicts with current capability ceiling; reconcile independently before proposing new work.")
    failed=set(terminal)
    for t in order:
        if set(tasks[t]["depends_on"])&failed:
            failed.add(t)
    unresolved=set(uncertain)
    for t in order:
        if set(tasks[t]["depends_on"])&unresolved:
            unresolved.add(t)
    remaining=spec["remaining_budget"]
    assignments=[]
    blocked={}
    for t in sorted(tasks.keys()-accepted-terminal-rs):
        task=tasks[t]
        if t in failed:
            blocked[t]="FAILED_DEPENDENCY";continue
        if t in unresolved:
            blocked[t]="WAIT_RECONCILIATION";continue
        if not set(task["depends_on"])<=accepted:
            blocked[t]="WAIT_DEPENDENCY";continue
        capable=[w for w in workers if set(task["requires"])<=declared[w]]
        if not capable:
            blocked[t]="NO_CAPABILITY";continue
        capable=[w for w in capable if set(task["requires"])<=effective[w]]
        if not capable:
            blocked[t]="CAPABILITY_CEILING";continue
        if task["cost"]>remaining:
            blocked[t]="BUDGET";continue
        available=[w for w in capable if load[w]<workers[w]["slots"]]
        if not available:
            blocked[t]="CAPACITY";continue
        chosen=min(available,key=lambda w:(len(effective[w]),load[w],w))
        assignments.append({"task_id":t,"worker_id":chosen,"cost":task["cost"]})
        remaining-=task["cost"]
        load[chosen]+=1
    if assignments:
        status="PLANNED"
    elif running:
        status="WAITING"
    elif accepted==tasks.keys():
        status="COMPLETE"
    else:
        status="BLOCKED"
    return {"status":status,"assignments":assignments,
            "expected_task_ids":[a["task_id"] for a in assignments],
            "blocked":blocked,"remaining_budget":remaining,
            "authorization_granted":False,
            "limitations":"A deterministic proposal, not a globally optimal schedule or execution approval. "
            "Caller must validate actual receipts, available resources and permissions; budget units are estimates."}

def unique_object(pairs):
    result={}
    for k,v in pairs:
        if k in result:
            raise ValueError("Duplicate JSON key.")
        result[k]=v
    return result

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",type=Path)
    parser.add_argument("--expected-only",action="store_true",help="Emit the proposed wave task-ID array only")
    args=parser.parse_args(argv)
    try:
        result=plan(json.loads(args.input.read_text(encoding="utf-8"),object_pairs_hook=unique_object))
    except (OSError,ValueError,RecursionError):
        result=invalid("Unable to read valid JSON.")
    if args.expected_only and result["status"]!="INVALID":
        print(json.dumps(result["expected_task_ids"],indent=2))
    else:
        print(json.dumps(result,indent=2,sort_keys=True))
    return 2 if result["status"]=="INVALID" else 0

if __name__=="__main__":
    raise SystemExit(main())
