# Agent Workplan

A small, model-agnostic, offline coordination component for agent teams. It turns a task dependency graph, worker capabilities, current task states, and a remaining allocation budget into a deterministic **proposed next wave**. No model vendor, network service or token is required.

Large agent harnesses can execute agents, retain memory and run tools. Agent Workplan deliberately concentrates on one narrower problem: deciding what is eligible to be assigned next, explicitly reporting blockers, and exporting the exact task IDs that a supervisor must verify. It is not a fork, clone, or complete runtime.

## Quick start

Python 3.9+; standard library only.

```sh
python agent_workplan.py example.json
python agent_workplan.py example.json --expected-only
python -m unittest -v
```

The example proposes two independent tasks across two workers; the final report stays blocked until their dependencies are accepted.

## Input contract

Use a JSON object containing exactly these fields (`uncertain` and `capability_ceiling` are optional):

| Field | Contract |
| --- | --- |
| tasks | Array of objects, each with unique `id`, `depends_on` (unique task IDs), `requires` (unique capability labels), and nonnegative integer `cost` (estimated allocation units) |
| workers | Array of unique `id`, `capabilities` (unique labels), and positive integer `slots` |
| accepted | Task IDs whose results the independent supervisor has accepted |
| uncertain (optional) | Task IDs with unresolved outcomes; never reassign automatically and hold descendants until independent reconciliation |
| terminal | Task IDs whose work was finally rejected/cancelled; descendants cannot be assigned |
| running | Object mapping in-flight task IDs to exact worker IDs |
| capability_ceiling (optional) | Supervisor-supplied object mapping every exact worker ID to unique allowed capability labels; the effective labels are the intersection of declarations and ceiling; never adds labels or grants access |
| remaining_budget | Nonnegative integer allocation budget already excluding reserved running work |

IDs and capability labels use letters, numbers, dot, underscore, hyphen or colon; IDs begin with a letter or number, maximum 128 characters. Nothing in a task configuration is executed. Capability labels describe eligibility, not permission grants. A malformed or contradictory input returns INVALID with exit status 2. If `capability_ceiling` is provided, missing or unknown workers and malformed lists fail closed. Tasks with declared workers but no effective matching capability remain blocked as `CAPABILITY_CEILING`. An existing running task conflicting with the ceiling makes the whole proposal INVALID for independent reconciliation; the planner never terminates active work. Omitting the field preserves the original behavior.

## How it works

The planner rejects duplicate identifiers, unknown dependencies, cycles, contradictory states and over-capacity running assignments. It sorts tasks by ID, reserves existing worker slots, requires accepted dependencies, skips terminal-task descendants and holds unresolved uncertain tasks and descendants for independent reconciliation, favors the eligible worker with the fewest capability labels, and decrements the supplied budget for every proposal. A stable tie-break makes identical inputs reproducible. It is a greedy planner, not a globally optimized scheduler.

Output includes `assignments`, estimated `remaining_budget`, `blocked` reasons, and `expected_task_ids`. PLANNED means proposals exist; WAITING means running work remains; COMPLETE means all tasks were accepted; BLOCKED means no assignments are currently eligible. None means that a model executed or that permissions were granted.

### Resume a real agent workflow

1. Define a scoped task graph and allowed worker labels.
2. Run the planner. A separate supervisor checks actual RAM, quota, tool permissions, safety and reservations before dispatching. This input is a snapshot; use an external lock or transaction if multiple planners can race.
3. Execute only authorized assignments using your chosen worker adapter. Record independently reviewed outcomes and actual cost in the manager, not this planner.
4. Save expected IDs from this exact wave, and verify receipts with [Local AI Receipt Check](https://github.com/ashirpcorp-creator/local-ai-receipt-check). That utility checks receipt coverage/format, not truth of recorded artifacts.
5. Change state to accepted only after real verification; record unresolved tasks as `uncertain`, not absent or falsely running; update terminal failures, running work, and remaining allocation budget from the supervisor; run again. An independent reconciliation can later replace an uncertain state; retain the original receipt unchanged and record the reconciliation separately.

```sh
# Captures the proposed task-ID list for receipt coverage:
python agent_workplan.py example.json --expected-only > expected.json
# After independently reviewed work exists, from a sibling installed checkout:
python ../local-ai-receipt-check/receipt_check.py reviewed.jsonl --expected expected.json
```

[Skill Manifest Preflight](https://github.com/ashirpcorp-creator/skill-manifest-preflight) is a separate metadata screening tool for proposed agent tools. Neither project grants or transfers access. Treat its `REVIEW_REQUIRED` and `ELEVATED_REVIEW_REQUIRED` as review requirements, not approval, even though both exit with code 0. Build a `capability_ceiling` only from the supervisor’s independently authorized capability snapshot, never by copying manifest declarations or the preflight exit code. The ceiling is an additional scheduling restriction, not a trusted OS or service permission boundary.

### Skill review handoff (synthetic)

```sh
python examples/demo_capability_ceiling.py ../skill-manifest-preflight/preflight.py
```

The demo runs the trusted sibling checker on a fictional manifest declaring workspace reads and shell execution. Its zero exit code still requires elevated review; a separate synthetic supervisor ceiling allows only workspace reads. The planner proposes inspection but blocks the shell task. Nothing is installed, fetched, or executed from the manifest.

### Windows PowerShell 5.1

On stock Windows PowerShell 5.1, redirection with `>` writes UTF-16LE; Receipt Check expects UTF-8. Expected IDs contain only ASCII, so this handoff produces compatible BOM-free text and checks the exit code before writing:

```powershell
$ids = python agent_workplan.py example.json --expected-only
if ($LASTEXITCODE -ne 0) { throw "Planner failed" }
$ids | Set-Content -Encoding Ascii expected.json
```

See [PowerShell character encoding](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_character_encoding?view=powershell-5.1). Always inspect the plan status; an empty expected-ID list is not evidence of completion.

### Interrupted worker demo

With a trusted local checkout of the latest sibling receipt checker:

```sh
python examples/demo_reconciliation.py ../local-ai-receipt-check/receipt_check.py
```

This synthetic two-wave walkthrough creates a temporary accepted artifact and an uncertain receipt. It proves full coverage can coexist with uncertainty, demonstrates missing and changed-artifact rejection, and compares a naive snapshot with the explicit uncertainty hold. Only after a **simulated separate human reconciliation** does the report task become eligible; original receipts remain unchanged. No real agent work happens.

## Limits

The planner makes no model calls, task dispatch, automatic retries, filesystem modifications, credential access, permission grants, resource monitoring, or learning. The separate synthetic demo writes only its temporary fixtures. Cost units are provided estimates, not measured API spend. A proposal alone is not evidence that work is complete, a receipt is truthful or a worker is trustworthy. Human/manager control remains independent.

MIT license. Reproducible bug reports and suggestions are welcome.
