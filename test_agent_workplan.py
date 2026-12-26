import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from agent_workplan import plan

def task(id, deps=(), caps=("text",), cost=2):
    return {"id":id,"depends_on":list(deps),"requires":list(caps),"cost":cost}
def worker(id, caps=("text",), slots=1):
    return {"id":id,"capabilities":list(caps),"slots":slots}
def spec(tasks=None, workers=None, budget=10):
    return {"tasks":tasks if tasks is not None else [task("a"),task("b",("a",))],
            "workers":workers if workers is not None else [worker("w")],
            "accepted":[], "terminal":[], "running":{}, "remaining_budget":budget}

class PlannerTests(unittest.TestCase):
    def test_dependency(self):
        r=plan(spec())
        self.assertEqual(r["assignments"],[{"task_id":"a","worker_id":"w","cost":2}])
        self.assertEqual(r["expected_task_ids"],["a"])
        self.assertEqual(r["blocked"]["b"],"WAIT_DEPENDENCY")
    def test_acceptance_unlocks(self):
        x=spec();x["accepted"]=["a"]
        self.assertEqual(plan(x)["expected_task_ids"],["b"])
    def test_running_not_accepted(self):
        x=spec();x["running"]={"a":"w"}
        r=plan(x);self.assertEqual(r["assignments"],[]);self.assertEqual(r["status"],"WAITING")
    def test_terminal_propagates(self):
        x=spec([task("a"),task("b",("a",)),task("c",("b",))]);x["terminal"]=["a"]
        r=plan(x);self.assertEqual(r["blocked"],{"b":"FAILED_DEPENDENCY","c":"FAILED_DEPENDENCY"})
        self.assertEqual(r["status"],"BLOCKED")
    def test_specialist_first(self):
        x=spec([task("a"),task("b",caps=("text","code"))],[worker("general",("text","code")),worker("specialist")])
        self.assertEqual(plan(x)["assignments"],[{"task_id":"a","worker_id":"specialist","cost":2},{"task_id":"b","worker_id":"general","cost":2}])
    def test_no_capability(self):
        r=plan(spec([task("a",caps=("code",))]));self.assertEqual(r["blocked"]["a"],"NO_CAPABILITY")
    def test_budget(self):
        r=plan(spec([task("a",cost=3),task("b",cost=5)],[worker("w",slots=2)],budget=4))
        self.assertEqual(r["expected_task_ids"],["a"]);self.assertEqual(r["remaining_budget"],1);self.assertEqual(r["blocked"]["b"],"BUDGET")
    def test_budget_no_launch(self):
        r=plan(spec(budget=0));self.assertEqual(r["status"],"BLOCKED");self.assertEqual(r["expected_task_ids"],[])
    def test_slot_limit(self):
        r=plan(spec([task("a"),task("b")]))
        self.assertEqual(r["blocked"]["b"],"CAPACITY")
    def test_running_reserves_slot(self):
        x=spec([task("a"),task("b")]);x["running"]={"a":"w"}
        self.assertEqual(plan(x)["blocked"]["b"],"CAPACITY")
    def test_no_charge_for_running(self):
        x=spec([task("a"),task("b")],[worker("w",slots=2)],budget=2);x["running"]={"a":"w"}
        r=plan(x);self.assertEqual(r["expected_task_ids"],["b"]);self.assertEqual(r["remaining_budget"],0)
    def test_deterministic(self):
        a=spec([task("z"),task("a")],[worker("w2"),worker("w1")])
        b=copy.deepcopy(a);b["tasks"].reverse();b["workers"].reverse()
        self.assertEqual(plan(a),plan(b))
    def test_duplicate_task(self):
        self.assertEqual(plan(spec([task("a"),task("a")]))["status"],"INVALID")
    def test_duplicate_worker(self):
        self.assertEqual(plan(spec(workers=[worker("x"),worker("x")]))["status"],"INVALID")
    def test_unknown_dependency(self):
        self.assertEqual(plan(spec([task("a",("missing",))]))["status"],"INVALID")
    def test_cycle(self):
        self.assertEqual(plan(spec([task("a",("b",)),task("b",("a",))]))["status"],"INVALID")
    def test_state_overlap(self):
        x=spec();x["accepted"]=["a"];x["running"]={"a":"w"}
        self.assertEqual(plan(x)["status"],"INVALID")
    def test_unknown_state(self):
        x=spec();x["accepted"]=["missing"];self.assertEqual(plan(x)["status"],"INVALID")
    def test_accepted_without_deps(self):
        x=spec();x["accepted"]=["b"];self.assertEqual(plan(x)["status"],"INVALID")
    def test_running_without_deps(self):
        x=spec();x["running"]={"b":"w"};self.assertEqual(plan(x)["status"],"INVALID")
    def test_running_over_capacity(self):
        x=spec([task("a"),task("b")]);x["running"]={"a":"w","b":"w"}
        self.assertEqual(plan(x)["status"],"INVALID")
    def test_running_wrong_capability(self):
        x=spec([task("a",caps=("code",))]);x["running"]={"a":"w"}
        self.assertEqual(plan(x)["status"],"INVALID")
    def test_bad_numbers(self):
        for invalid in (-1, True, 1.5):
            self.assertEqual(plan(spec(budget=invalid))["status"],"INVALID")
            self.assertEqual(plan(spec([task("a",cost=invalid)]))["status"],"INVALID")
    def test_complete(self):
        x=spec();x["accepted"]=["a","b"];self.assertEqual(plan(x)["status"],"COMPLETE")
    def test_invalid_input(self):
        self.assertEqual(plan(None)["status"],"INVALID")
        x=spec();x["unexpected"]="value";self.assertEqual(plan(x)["status"],"INVALID")
    def test_no_mutation(self):
        x=spec();before=copy.deepcopy(x);plan(x);self.assertEqual(x,before)
    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"plan.json";p.write_text(json.dumps(spec()))
            script=Path(__file__).with_name("agent_workplan.py")
            r=subprocess.run([sys.executable,str(script),str(p)],capture_output=True,text=True)
            self.assertEqual(r.returncode,0)
            self.assertEqual(json.loads(r.stdout)["expected_task_ids"],["a"])
            p.write_text('{"tasks":[],"tasks":[]}')
            r=subprocess.run([sys.executable,str(script),str(p)],capture_output=True,text=True)
            self.assertEqual(r.returncode,2)
    def test_expected_only_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"plan.json";p.write_text(json.dumps(spec()))
            script=Path(__file__).with_name("agent_workplan.py")
            r=subprocess.run([sys.executable,str(script),str(p),"--expected-only"],capture_output=True,text=True)
            self.assertEqual(r.returncode,0)
            self.assertEqual(json.loads(r.stdout),["a"])
    def test_uncertain_not_redispatched(self):
        x=spec();x["uncertain"]=["a"]
        r=plan(x)
        self.assertEqual(r["status"],"BLOCKED")
        self.assertEqual(r["expected_task_ids"],[])
        self.assertEqual(r["blocked"],{"a":"WAIT_RECONCILIATION","b":"WAIT_RECONCILIATION"})
    def test_uncertain_transitive_hold(self):
        x=spec([task("a"),task("b",("a",)),task("c",("b",))]);x["uncertain"]=["a"]
        self.assertEqual(plan(x)["blocked"],{k:"WAIT_RECONCILIATION" for k in ("a","b","c")})
    def test_unrelated_work_continues(self):
        x=spec([task("a"),task("b",("a",)),task("independent")]);x["uncertain"]=["a"]
        self.assertEqual(plan(x)["expected_task_ids"],["independent"])
    def test_reconciled_state_unlocks(self):
        x=spec();x["uncertain"]=["a"]
        self.assertEqual(plan(x)["expected_task_ids"],[])
        x["uncertain"]=[];x["accepted"]=["a"]
        self.assertEqual(plan(x)["expected_task_ids"],["b"])
    def test_no_overlap_uncertain(self):
        for field,value in (("accepted",["a"]),("terminal",["a"]),("running",{"a":"w"})):
            with self.subTest(field=field):
                x=spec();x["uncertain"]=["a"];x[field]=value
                self.assertEqual(plan(x)["status"],"INVALID")
    def test_uncertain_missing_dependency(self):
        x=spec();x["uncertain"]=["b"]
        self.assertEqual(plan(x)["status"],"INVALID")
    def test_bad_uncertain_input(self):
        for v in (["missing"],["a","a"],"a",None):
            with self.subTest(v=v):
                x=spec();x["uncertain"]=v
                self.assertEqual(plan(x)["status"],"INVALID")
    def test_failed_precedence(self):
        x=spec([task("a"),task("b"),task("c",("a","b"))])
        x["terminal"]=["a"];x["uncertain"]=["b"]
        self.assertEqual(plan(x)["blocked"]["c"],"FAILED_DEPENDENCY")

class CapabilityCeilingTests(unittest.TestCase):
    def test_denies_unreviewed_declared_capability(self):
        x=spec([task("a",caps=("read_workspace",)),task("b",caps=("shell_execute",))],
               [worker("w",("read_workspace","shell_execute"),2)])
        x["capability_ceiling"]={"w":["read_workspace"]}
        r=plan(x)
        self.assertEqual(r["expected_task_ids"],["a"])
        self.assertEqual(r["blocked"]["b"],"CAPABILITY_CEILING")
        self.assertFalse(r["authorization_granted"])
    def test_ceiling_never_adds_capability(self):
        x=spec([task("a",caps=("shell_execute",))])
        x["capability_ceiling"]={"w":["text","shell_execute"]}
        r=plan(x);self.assertEqual(r["status"],"BLOCKED")
        self.assertEqual(r["blocked"]["a"],"NO_CAPABILITY")
    def test_empty_worker_ceiling_allows_capability_free_task_only(self):
        x=spec([task("a"),task("b",caps=())])
        x["capability_ceiling"]={"w":[]}
        self.assertEqual(plan(x)["expected_task_ids"],["b"])
        self.assertEqual(plan(x)["blocked"]["a"],"CAPABILITY_CEILING")
    def test_invalid_snapshot_fails_closed(self):
        for ceiling in ({},{"other":["text"]},{"w":"text"},{"w":["text","text"]},None):
            with self.subTest(ceiling=ceiling):
                x=spec();x["capability_ceiling"]=ceiling
                self.assertEqual(plan(x)["status"],"INVALID")
    def test_conflicting_running_snapshot_holds_no_new_assignments(self):
        x=spec([task("a"),task("b",caps=())],[worker("w",slots=2)])
        x["running"]={"a":"w"};x["capability_ceiling"]={"w":[]}
        before=copy.deepcopy(x);r=plan(x)
        self.assertEqual(r["status"],"INVALID")
        self.assertIn("running",r["reason"].lower())
        self.assertEqual(r["expected_task_ids"],[])
        self.assertEqual(x,before)
    def test_older_snapshots_unchanged(self):
        x=spec();y=copy.deepcopy(x);y["capability_ceiling"]={"w":["text"]}
        self.assertEqual(plan(x),plan(y))

if __name__=="__main__":
    unittest.main()
