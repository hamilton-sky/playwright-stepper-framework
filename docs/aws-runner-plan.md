# AWS Runner — executing exported plans on this engine

**Status:** proposal. Nothing here is built. The measurements are real; the tickets are not yet
tried.

Another project — `aws-resource-tools` — authors AWS verification plans in a visual editor and
exports them as JSON matching sixteen schemas. It executes nothing: *"the runner lives in another
repository and the schemas are the entire interface between them."* This plan asks whether that
runner can be this engine, and proposes a route that reaches three quarters of their corpus
**without touching `StepRunner` at all**.

It also answers the question that keeps coming up first — *why can't the engine nest?* — in §4,
because the answer turns out to decide the build order.

**The recommendation, up front.** Build the AWS domain first; it is needed either way (§5, P0–P2).
Then add nesting as a **per-domain scope** — the fifth thing a `Domain` declares, alongside its
session, hooks, conditions and preflight (§4.5) — rather than as an AWS feature or a flattening
pre-pass. The flattener in §3 stays in this plan as a stopgap with a measured reach, not as the
destination.

---

## 0. The contract this is written against

One file crosses. Nothing else.

| | |
|---|---|
| Envelope | `plan.json`, `schema_version: "1.1"` |
| Schemas | 16, published as data — the runner reads them, never vendors a copy |
| Blocks | 13, dispatched on one key: `block: "<ns>:<name>"` |
| Nesting | `steps[]` on the envelope every block shares; 9 of the 13 hold items |
| Assertions | `expect` on the step, required on every block that can fail |
| Values | 11 typed forms, resolved at any depth |

Two corpora will arrive, and they prove different things:

| Corpus | Count | Steps | What it is |
|---|--:|--:|---|
| deployment, with CloudFormation | 16 | 147 | generated from a read-only source corpus |
| deployment, without CloudFormation | 16 | 209 | the same scenarios, no stack deploys |
| authoring | 12 | — | hand-built in the editor; reaches value forms the deployment set never touches |

**`core:block` writes its steps into the plan.** The runner needs no library, no block service and
no network at run time. A runner that calls back to the authoring service is a defect, not a
feature.

---

## 1. What this engine already gives, unchanged

Not a rewrite. The expensive part is done, and `docs/universal-runner-plan.md` plus
`docs/mixed-domain-plan.md` are the record of doing it.

| Component | Why it already fits |
|---|---|
| `Domain` (`bootstrap/session.py:301`) | five fields, four optional — an `aws` domain declares itself from one folder |
| `register_all_sites` | globs `sites/*/register.py`; no central file lists the domains |
| `SessionSet` | lazy open, reverse-order close, routed per step by the action's domain |
| `preflight` vs `validate` | *is this well-formed* and *can I do this here* are already separate questions, and a plan needs both |
| `SubStepRunnerMixin` | substitutions, `when`, and per-domain session routing for nested steps, already written |
| retry · `continue_on_failure` · observers · reporters | a working spine |
| 1064 browser-free unit tests | and a run that proves Playwright never reaches `sys.modules` |

`sites/db/` is the template an `aws` domain copies. It exists to prove exactly the claim this plan
leans on: the session abstraction is not browser-shaped.

### What an AWS runner uses, and what it never touches

Measured across the tree, `.py` only, tests excluded. Worth stating plainly before anyone assumes
this is a small addition to a framework they will otherwise get for free.

```
   USED BY A PLAN RUN                      NEVER REACHED
   ────────────────────────────────        ──────────────────────────────
   engine core        78 KB                engine resolvers · healer ·
     runner, session, interfaces             ai · browser · pages   124 KB
   engine actions     74 KB                poms/                   141 KB
     factory, flow, sub_step_mixin         sites/ glue + workflows  102 KB
   engine reporter    24 KB
   engine planner     19 KB  (replaced)
```

Roughly a fifth of the framework. That fifth is the expensive one — the domain seam, the session
lifecycle, the retry loop and the reporter — but an AWS runner should expect to carry the rest as
dead weight, or to live in a package that imports only what it uses.

---

## 2. The mismatch, in one picture

```
   A WORKFLOW — what this engine runs        A PLAN — what arrives
   ─────────────────────────────────         ─────────────────────────────
   {                                         {
     "name": "sd_happy_path",                  "schema_version": "1.1",
     "variables": {...},                       "inputs": {...},
     "steps": [                                "examples": [...],
       { "action": "click",                    "steps": [
         "extra": {...},                         { "id": "bucket_stack",
         "when": {...},                            "name": "...",
         "retry": 2 },                             "block": "cfn:deploy_stack",
       ...                                         "params": {...},
     ]                                             "expect": {...},
   }                                               "steps": [ ... ]  ◄── on EVERY
                                                 },                      block
                                               ]
   flat · action-keyed · extra is a bag      }
   children are an action's private
   business                                  a tree · block-keyed · params are
                                             typed values · every step has an id
                                             other steps address it by
```

Four gaps, and only one of them is about AWS:

1. `params` are typed value forms; `extra` is an untyped bag.
2. A step's result is addressable by its `id` — `put_object.response.ETag`.
3. Containers put something *in effect* for their subtree — credentials, a region, bound names.
4. `expect` is a field on the step, not an action that follows it.

### The full list, and where each one is answered

| | Gap | Answered by |
|---|---|---|
| G1 | steps are not a tree (`interfaces.py:69`, `planner/domains.py:61`) | §3 hoisting · §4.3 N1 |
| G2 | no step `id`, no automatic result namespace (`interfaces.py:69`, `:105`) | §3 rule 3 · §4.3 N3 |
| G3 | `{{name}}` over one flat lookup, not 11 typed forms over 5 namespaces | §3 rule 3 · §4.3 N2 |
| G4 | no frame stack — one shared context for the whole run (`interfaces.py:126`) | §3 rule 1 · §4.3 N2 |
| G5 | one session per domain per run (`session.py:84`) | the credential stack, §4.3 |
| G6 | assertions are actions; `expect` is declarative and required | §3 rule 4 · F3 |
| G7 | a negative outcome is a pass, and the deny source must be attributed | F3 |
| G8 | `retries` is a value form, not an `int` (`interfaces.py:79`) | resolved by the flattener |
| G9 | no teardown phase — `cleanup`, `role: teardown`, `delete_after_test` | §6, blocked upstream |
| G10 | `inputs` + `examples` is a run matrix; `--vars` is one dict, one run | P6 |
| G11 | asyncio throughout, botocore blocks | §6 |
| G12 | nothing reads the schemas (`planner/validator.py`) | P0 |

Route A answers seven of the twelve by rewriting the plan rather than the engine. That is its whole
argument.

---

## 3. Route A — flatten first, change nothing

**The insight: a frame only ever narrows as you descend.** Nothing in the format lets a child widen
what its parent put in effect. So a frame can be *hoisted* — carried down the tree and baked into
each leaf it governs — and the tree becomes a list this engine already runs.

```
   core:block                             aws_call  s3:CreateBucket   acct 1111… · eu-west-1
     core:set_account  111122223333       aws_call  s3:PutObject      acct 1111… · eu-west-1
       core:set_region  eu-west-1    ──►  aws_call  s3:GetObject      acct 1111… · eu-west-1
         core:resource                    aws_call  s3:DeleteBucket   acct 1111… · eu-west-1
         aws:call × 8
```

### Measured against the without-CloudFormation corpus

| | |
|--:|---|
| **12 of 16** | scenarios contain **no control-flow block at all** — pure scope nesting around leaves |
| 4 | contain `core:wait_for` — 7 occurrences in the whole corpus |
| 6 | deepest nesting, in levels |
| 0 | occurrences of `core:foreach`, `core:if` or `core:retry` anywhere in either deployment corpus |

Twelve scenarios flatten with nothing left over. That is the case for doing this first.

### What the pre-pass does

1. **Walk the tree, carrying a frame.** Each container merges what it sets into the frame its
   children see. `core:set_account` → credentials; `core:set_region` → region; `core:vars` and
   `core:block` → bound names.
2. **Emit one workflow step per leaf**, with the frame written into `extra`.
3. **Rewrite refs as tokens.** `{"ref": "put_object.response.ETag"}` becomes
   `{{put_object.response.ETag}}`, and each AWS action stores its response under its step id — so
   `interpolation.py` resolves it with no change. It already keeps a pure reference's *type*, which
   the format requires (`0` is not `"0"`).
4. **Carry `expect` into `extra`** and let the AWS action evaluate it, rather than emitting a second
   assertion step. One step in, one result out, and a failed expectation is that step's failure.

### What it cannot do, and that is the point

Anything that **re-runs, skips or repeats** a subtree: `core:wait_for`, `core:if`, `core:foreach`,
`core:retry`. Hoisting is a one-pass rewrite; those four need the tree at run time. The corpus says
that is one block and four scenarios today — and §4.4 costs it at one file.

### Tickets

| | Ticket | Done when |
|---|---|---|
| **F1** | `sites/aws/` — `Domain`, session, preflight. Credentials from a settings file; no calls yet. | `validate` prints `[aws]` for an AWS workflow and `run` refuses with a named reason when no credentials are configured. |
| **F2** | `aws_call` action — botocore operation from `service:Operation`, params from `extra`, response stored under the step id. | A hand-written workflow does `s3:ListBuckets` against a real account and stores the response. |
| **F3** | `expect` evaluation inside the action — `outcome`, `match[]`, `assert_mode`. | A step expecting `access_denied` **passes** on `AccessDenied` and fails on success. |
| **F4** | The flattener — plan 1.1 → workflow JSON. | `11-s3-existing-bucket` (7 steps, 5 block types, no control flow) flattens and runs end to end. |
| **F5** | Flatten the rest. | All 12 control-flow-free scenarios run; the flattener **refuses** the other 4 with a message naming the block, rather than silently dropping it. |

F5's refusal matters more than it looks. A flattener that quietly drops a `core:wait_for` produces a
run that passes without ever having waited — the same shape of bug `interpolation.py` was hardened
against, and for the same reason.

---

## 4. Nesting — why it is awkward, and what to do about it

### 4.1 The engine nests already

`for_each_item`, `parallel`, `paginate`, `ensure_login` and `run_workflow` all run children, and
`SubStepRunnerMixin` gives them substitutions, `when` evaluation, `dict_to_step_config`, and
per-domain session routing for each child. Recursion is not the missing thing.

**What is missing is that nesting is an action's private business, and it establishes no scope.** A
`for_each_item` decides for itself where its children live and what they can see. Nothing in the
engine says *children*, and nothing says *in effect for*.

### 4.2 The three places that make scoped nesting awkward

```
  ┌────────────────────────────────────────────────────────────────────┐
  │  N-L1  interfaces.py:69   StepConfig                               │
  │        no children field — a nesting action puts them in `extra`,  │
  │        in whatever shape it likes                                  │
  │        → planner/domains.py:61 finds them by hunting the whole of  │
  │          `extra` for anything with an "action" key                 │
  ├────────────────────────────────────────────────────────────────────┤
  │  N-L2  interfaces.py:126  ExecutionContext                         │
  │        one flat bag for the whole run, deliberately: it is how a   │
  │        value a web step scraped reaches a db step                  │
  │        → a scope that ends has nowhere to live, and nothing pops   │
  ├────────────────────────────────────────────────────────────────────┤
  │  N-L3  session.py:84      SessionSet                               │
  │        keyed by domain, one session per domain per run             │
  │        → a subtree that changes credentials has nowhere to put     │
  │          them; cross-account plans need several live at once       │
  └────────────────────────────────────────────────────────────────────┘
```

N-L2 is the interesting one, because it is not a defect. The flat context is load-bearing for the
mixed-domain work and its docstring says so. Scoping must be added *under* it, not instead of it.

### 4.3 If we want real nesting: four additive changes, in this order

Each one hides behind a seam that already exists, which is what makes them safe to do one at a time.

| | Change | The seam it hides behind | What breaks if it is wrong |
|---|---|---|---|
| **N1** | `steps: list[StepConfig]` on `StepConfig`; `JsonFilePlanner` recurses; `domains_in_step` reads `step.steps` instead of hunting `extra` | workflows with no `steps` key are unaffected | nothing existing — it is a new optional field |
| **N2** | a frame stack inside `ExecutionContext`, consulted by `get()` innermost-first, then counts, then `_data` | **`context.get` is the single lookup** — `when_eval`, `interpolation` and all 44 actions call it and nothing else | a leaked frame makes a later step see a value it should not; test by popping and asserting absence |
| **N3** | `id` on `StepConfig`; the runner records `results[step.id] = output` after each step; `interpolation` resolves dotted names | a dotted token resolves to nothing today, so no existing workflow can be relying on one | a step id colliding with a stored key — reserve the namespace |
| **N4** | a `ScopedAction` contract: an action with children declares *what it puts in effect*, and **the runner** pushes and pops it | `ActionStrategy` is untouched; only actions that opt in change | an action that pushes its own frame and forgets to pop — which is why the runner owns the stack, not the action |

N4 is the one worth being stubborn about. Retry, `when` and session routing are already the runner's
and not the action's, and scope belongs in the same place for the same reason: an action that owns
its own lifecycle is an action that can leak one.

**What not to do: leave `SessionSet` alone.** It is keyed by domain and should stay that way. The
AWS domain's "session" is a *credential stack* that vends a client for whichever frame is in effect,
so cross-account plans need one session and several frames — not several sessions.

### 4.4 If all we need is `wait_for`

Then none of §4.3 is needed. `core:wait_for` is one dispatcher action on `SubStepRunnerMixin`: run
the children, evaluate one matcher, sleep, repeat until it holds or the window expires. That is the
shape `for_each_item` already has, in one file, with no engine change.

### 4.5 Scope as the next per-domain seam — the recommendation

If nesting is built, **it must not be built for AWS.** This engine already makes four things
per-domain — the session, the hooks, the `when` vocabulary and the preflight — and a scope is the
fifth. Designed that way it is not an AWS feature that other domains tolerate; it is the thing that
lets one run hold a browser scope, a transaction and an assumed role at the same time.

A scope is two things, and only two:

```
   a named set of values the children can read        →  the frame (§4.3 N2)
   an enter/exit pair on the domain's own session     →  the new part
```

The second half is what makes it worth doing, because **exit must run even when a child fails** —
and that single guarantee is disposal, rollback and restore, all at once, for every domain:

| Domain | Scope | enter | exit (always runs) |
|---|---|---|---|
| `aws` | `set_account` | assume the role; frame carries `credentials`, `account_id` | drop the cached client |
| `aws` | `set_region` | frame carries `region` | — |
| `aws` | `resource` | register a handle | dispose it, unless adopted |
| `db` | `transaction` | `BEGIN` | `COMMIT`, or `ROLLBACK` if a child failed |
| `web` | `within_frame` | resolver root ← the iframe | restore the previous root |
| `web` | `on_tab` | open a page; frame carries `tab` | close it |
| `core` | `vars` | frame carries the bound names | — |

The db row is the one that matters most. `sites/db/` exists because `_noop` could not prove the
*session* contract was free of Playwright — a sqlite connection has real lifecycle, so it was the
first thing that could. **A transaction is the same test for scope**: it has a real enter, a real
exit, and an exit that must differ on failure. If `db:transaction` rolls back a failed child using
nothing but the engine's scope machinery, the abstraction is domain-neutral. If it cannot, the
design was AWS-shaped and nobody found out until the second domain arrived.

The shape it takes in code, mirroring how conditions and preflight already arrive:

```
  Domain(name=…, session=…, hooks=…, shared=…, conditions=…, preflight=…, scopes=…)
                                                                          ▲
                                                        the domain's scope vocabulary,
                                                        registered from its own folder

  class ScopeStrategy(ActionStrategy):
      async def enter(self, session, step, context) -> dict:   # returns the frame
      async def exit(self, session, step, context, *, failed: bool) -> None

  StepRunner:
      frame = await action.enter(...)          # the RUNNER owns the stack,
      context.push(frame)                      # not the action
      try:     run children
      finally: context.pop(); await action.exit(..., failed=…)
```

Four things not to do, each for a reason this repo has already paid for once:

- **Do not let an action push its own frame.** Retry, `when` and session routing are the runner's,
  not the action's. A scope an action owns is a scope an action can leak.
- **Do not make `SessionSet` scope-aware.** It stays keyed by domain. A domain whose scopes change
  identity — AWS — makes its session a *stack* that reads the frame in effect.
- **Do not add a scope step *type*.** A scope is an action that has children, so dispatch stays one
  path and `validate` keeps working.
- **Do not invent a second condition grammar.** `when` on a scope is the `when` that already exists.

**So the honest sequencing is:** Route A (§3) needs no nesting at all. `wait_for` needs
nesting-as-an-action (§4.4). Everything else — scopes, addressable results, a first-class `expect` —
is §4.3 plus this section, and it is the only version that pays for itself across more than one
domain.

---

## 5. Build order

The first three phases are unconditional: **the AWS domain is needed in every version of this**, and
it is worth building before the engine question is settled, because it is the half that can be
proved against a real account on its own.

| | Phase | Done when |
|---|---|---|
| **P0** | Read the 16 schemas; validate without executing. | Both deployment corpora report 0 problems — 147 and 209 steps. |
| **P1** | §3 F1–F2 — `sites/aws/`, credentials, `aws_call`. | A hand-written workflow calls a real account and stores the response. |
| **P2** | §3 F3 — `expect` inside the action. | A step expecting `access_denied` passes on `AccessDenied` and fails on success. |

Then the fork. Both roads reach a running corpus; they differ in what is left behind afterwards.

| | Road | Cost | What remains |
|---|---|---|---|
| **A** | §3 F4–F5, the flattener | days | a pre-pass that is thrown away when §4.5 lands. The AWS domain survives; the flattener does not. |
| **B** | §4.3 N1–N4 + §4.5, scopes | weeks | an engine that nests for every domain, and no pre-pass at all |

**Take B if the goal is the engine.** Take A first only if something has to be demonstrated before B
can land — it is a stopgap, and the plan should say so out loud rather than discover it later.

| | Phase (road B) | Done when |
|---|---|---|
| **P3** | N1 + N2 — `steps` on the envelope, frames under `context.get()`. | The unit suite is green untouched; a nested no-op workflow reads a value its parent set and cannot read it after the parent ends. |
| **P4** | §4.5 — `ScopeStrategy`, `Domain.scopes`, enter/exit owned by the runner. **Proved with `db:transaction`, not with AWS.** | A db workflow whose third child fails leaves the table unchanged, and the same run reports that child failed. |
| **P5** | The AWS scopes — `set_account`, `set_region`, `resource`. | 12 of 16 without-CloudFormation scenarios run from the tree, no flattening. |
| **P6** | §4.4 `wait_for`; then N3, addressable results. | 16 of 16 run; refs resolve as dotted paths rather than rewritten tokens. |
| **P7** | `cfn:deploy_stack`. | The with-CloudFormation corpus runs and leaves nothing behind. |
| **P8** | The authoring corpus, and the four non-`response` subjects. | 12 authoring plans run; each of CloudTrail, Config, policy simulation and CloudWatch has one scenario that fails when what it reads is wrong. |

P4 is the phase this plan would defend hardest. Proving a new abstraction with the domain it was
designed for proves nothing — `sites/db/` is in the tree because somebody already learned that about
sessions.

---

## 6. What this plan does not decide

- **Whether to write this at all.** A runner for this format was built once, in the authoring
  project, and removed from it: ~2,331 lines, 192 tests, taken out with the commit message *"Take
  the runner out of planforge, and keep only the contract between them."* It is recoverable from
  that repository's history. It already had the scope stack, disposal, the eleven value forms and
  all thirteen blocks. **Porting its five responsibilities onto this engine's seams one at a time is
  the only route where every step has a reference to test against**, and it deserves weighing
  against §3 before F1 is written.
- **Teardown.** The format's `cleanup` is dropped by the authoring repo's converter, and none of the
  21 entries its corpus authors is a value the 1.1 schema accepts. Blocked upstream; tracked there.
- **`async` against a blocking SDK.** This engine is asyncio throughout and botocore is not. Every
  call goes through a thread executor or the run serialises by accident.
- **Where this lives.** A branch here, or a package that imports the engine. §3 needs no core change,
  so both stay open.
