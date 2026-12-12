# Operon 6.0 Technical Report

> Version 6.0.0 · written as of 2026-12-11 · scope: single-machine and remote execution
> This report describes Operon's model, object lifecycle, and protocol constraints. The full
> Chinese text of the protocol articles is in `docs/design/protocols/*.zh.md`; the frozen
> English copies are same-named files in the same directory.

## 0. How to read this document

This report answers only three questions: which objects exist in the system, how one run
travels from installation to deletion, and which protocols constrain each step. It is neither
an API manual nor a record of decisions.

Suggested reading order:

1. Read §1 first. What each of the thirteen objects is, how its identity is computed, and who
   owns it; every later chapter assumes you already know these names.
2. Then read the lifecycle once following §2, whose order is the order in which one real run
   happens: installation → operator library → graph → capsule → assets → remote → run and
   receipt → return and recovery → upgrade and deletion.
3. Each section has a fixed shape of six parts: Purpose, Prerequisites and inputs, Actions,
   Protocol constraints, Artifacts and observable results, Failure and current state; the
   protocol constraints of that stretch, with its diagram, close the section. When time
   is short, read only the last two parts.
4. When you need the protocol text itself, see Appendix A: what each of the thirteen protocols
   governs, where the full text is, and which section inlines its constraints; the body does not
   repeat the articles.
5. For implementation details see Appendix B; to locate code see Appendix C; for terms and the
   legend see Appendix D.
6. The text describes design and failure paths only, not implementation progress.

### 0.1 Structure of this book

```text
0 How to read this document
I Model and mechanisms
  1 Objects, identity, boundaries ── define first, use later
  2 Lifecycle (in the time order of one run)
    2.1 Installation              wheel → runnable root
    2.2 Library and operators     declaration, identity, publication
    2.3 Graph                     session, edit, validation, commit
    2.4 Capsule                   plan tree, run tree, digests
    2.5 Assets                    asset store, manifest, generation
    2.6 Plans and instructions    plan, instruction, response vs receipt, tree selection
    2.7 Run and receipt           step, events.log, receipt
    2.8 Return and recovery       result capsule, verification prefix
    2.9 Upgrade and deletion      install new tree, delete tree, delete root
  3 Cross-cutting invariants      reject on failure, no call-back, review
Appendix A Protocol index         the thirteen protocols, where each full text lives
Appendix B Implementation details fifteen mechanisms, four sentences each
Appendix C Code map               location → symbol → purpose
Appendix D Terms and legend       quick-reference table and four arrows
```

The thirteen protocols are not separate chapters: each appears as a "Protocol constraints" block at
the end of the lifecycle section it belongs to, listing only must, forbidden, failure codes and
field invariants. The full articles live under `docs/design/protocols/`, English original and
Chinese translation side by side. Subsection numbers inside a protocol (such as
`CAPSULE-MANIFEST-v1 §4`) belong to that protocol and are cited with the protocol name.

### 0.2 Legend

The body's diagrams use only four arrows, with fixed meanings:

- `→` synchronous call; the caller waits for the return before continuing.
- `⇢` asynchronous or polling; the initiator does not wait and looks again after an interval.
- `⇠` return; data flows from the executor to the owner.
- A solid line is within one session or one process; a dashed line is across sessions, machines,
  or time.
- Monospace diagrams are directory trees or field trees; indentation means containment, and a
  trailing `/` means a directory.

Each diagram appears only once in the book; later text cites it as "see §x.y".

### 0.3 Factual baseline

- Application version 6.0.0; operator library 3.0.0; operator SDK protocol 4.0; graph protocol
  `operon.graph/1`.
- Thirteen protocols: five were signed frozen on 2026-12-10 (`APPROVAL-2.5.json` and `freeze.json`
  are in the same directory); `GRAPH-v1`, `PLAN-PUBLISH-v1`, `INSTRUCTION-v1` and `GATEWAY-v1` are
  additional protocols from 2026-12-11, outside the signed set (GATEWAY-v1 is not frozen); `PROVISION-v1`,
  `LIBRARY-WHEEL-v1` and `OPERATOR-CATALOG-v1` remain drafts.
- `file:line` references in the report follow the 2026-12-11 working tree; after code moves, the
  symbol name is authoritative.
- Counted figures: 1079 built-in operators, 111 Readers, 7 providers, see Appendix C.1.

## Part I Model and Mechanisms

### 1. Objects, identity, and boundaries

Everything in Operon that can be installed, committed, copied, executed, or held accountable is
one of the thirteen objects below. Each object has an identity that can be computed
independently, an explicit creator, and one irreversible path to becoming stale. Memorize this
table first; the ten sections that follow only unfold it in time order.

#### 1.1 The thirteen objects

| Object | Identity | Creator | Mutability |
| --- | --- | --- | --- |
| Application | version number (6.0.0) + artifact sha256 | release pipeline | immutable per release |
| Tree | `tree_fp` = `"tf-"` + first 32 hex of sha256(root fingerprint + version + installed_at) | installer | fixed once installed; any number of trees of one version may coexist; no current pointer |
| Library | name + version + `library-v<version>` tag | library maintainer | immutable after publication |
| Operator | `code_sha` / `declaration_sha` / `execution_sha` | operator author | changes only on a version bump |
| Graph | `format:"operon.graph/1"` + revision number + node pins | user | editable, frozen after commit |
| Session | session id + revision number | application | increments while editing |
| Capsule | `sbx1_` + `plan_sha256` | commit action | frozen, never rewritten |
| Asset plan | `asset-plan/1` + plan file sha256 | user or commit action | immutable once generated |
| Asset entry | manifest `id` + `sha256` | asset signer | manifest increments by `seq` |
| Slot | `slot_abi` + `slot_version` + SDK digest | application release | frozen per ABI |
| Job | `run_id` | commit action | append-only, never written back |
| Receipt | `run_id` + `dispatch_id` + chained `seq` | executor | append-only |
| Remote connection | pairing id + trust level | pairing flow | revocable |

Three things to notice when reading the table. First, identities are **computed**, not
auto-increment numbers in a database; the same thing must compute to the same name on two
machines before the two can verify each other. Second, in the "mutability" column only graphs
and sessions are "editable"; everything else is either written once or append-only. Third, the
creator column decides who may change it: write permission follows the creator, not the
convenience of the user.

One scheduling role sits outside the table: the **pool gateway**. It is **not an object that
is installed or copied** but the local root's **only external egress and only scheduler**: it
starts and stops trees here, accepts submissions, validates instructions and selects the
executing tree. Trees are not interconnected. A tree's only outward capability is to
**publish plans and instructions** — an abstract delivery, not a network connection initiated
by the tree. **Every install root always has a gateway role**: with no explicit configuration
the default command is `operon gateway serve`; the process starts on demand, retires when idle
and is a single instance at any moment. The process may stop, but the fact that the root has a
gateway never disappears (GATEWAY-v1 §0). Users operate on trees; when needed they choose which
gateway to use, the local root by default (§2.6).

#### 1.2 How identity is computed

```text
implementation source ──normalize──▶ code_sha ─────────┐
params JSON + Markdown ──▶ declaration_sha ────────────┼─▶ pin of a graph node
all wheel bytes ──▶ execution_sha ─────────────────────┘

graph (committed) + environment lock ──▶ plan_sha256 ──▶ capsule_id = "sbx1_" + plan_sha256

root fingerprint + application version + installed_at ──▶ tree_fp
```

This chain answers only one question: **will this execution change**. Editing documentation must
not invalidate a saved graph, so `declaration_sha` does not enter the pin; swapping the wheel or
changing dependencies must make an old pin mismatch explicitly, so `execution_sha` does enter
it. The capsule name is derived from the plan digest, which means one plan always gets the same
name: copying, retransmitting, and returning never produce a second identity.

What each of the three hashes covers is in Appendix B.2; the matching rules between a graph pin
and the three provider forms are also in Appendix B.2. Here you only need to remember: **a pin
matches execution identity, not the descriptor**.

#### 1.3 Ownership and boundaries

Ownership is cut by source directory, not by feature. One directory belongs to exactly one
product, and cross-product calls pass only through the SDK contract.

| Owner | Source directory | Release artifact |
| --- | --- | --- |
| Application / engine / CLI / HTTP / MCP / desktop | `operon/`, `operon_sdk/`, `src/core/`, `src/task/`, `src/web/`, `frontend/`, `desktop/` | `operon_studio` wheel, Lite/Full desktop archives |
| Reference operators and Readers | `library/seed/src/task/step/steps/`, `library/seed/src/reader/readers/` | native `.operon-library.zip` and `.whl` |
| Factory metadata and templates | `library/seed/operon/`, `library/seed/src/web/`, `library/seed/routes/` | `operon_builtin_library` seed wheel |

Four invariants hold the boundary:

1. Application code depends only on the SDK contract and does not import concrete analysis
   implementations; the HTTP service imports no implementation module.
2. The legacy entry-point names in `library/seed/` are intentional compatibility identifiers:
   moving files does not change hashes, so saved graph pins keep holding. The old namespace
   keeps only a lazy positional bridge (lazy bridge); all new implementations go into seed.
3. Both products live in one repository, but versions, tags, artifacts, and release cadence are
   independent; a library tag looks like `library-v<version>`, and an application release records
   the exact library source it was built with.
4. Readers and operators share the declaration and execution contract; the only difference is
   `kind` in the declaration: a Reader produces no analysis conclusion, it only turns input files
   into structured data.

Two practical conclusions follow. Installing a library does not install the application as a
side effect: a library is a passenger on the tree, not a part of the tree. Changing the
application does not change the library as a side effect: slots live in the same tree as the
application, while libraries and operators are each fixed by `tree_fp`.

```mermaid
flowchart LR
  A[Application 6.0.0] -->|built-in| T[Tree<br/>tree_fp]
  L[Library 3.0.0] -->|installed into| T
  T -->|declares| O[Operator<br/>code/declaration/execution_sha]
  O -->|assembled into| G[Graph]
  G -->|committed as| C[Capsule sbx1_plan_sha256]
  C -->|executes on| E[Another tree]
  E -->|receipt + result capsule| A
```

This diagram draws only ownership, not data flow: the application owns the tree, the tree owns
the slots, and a library attaches to the tree through an installation record; once a capsule is
created it is independent of the tree that made it.

**Why it is this way.** The boundary is pinned to import relations rather than to features or
menus because an operator's dependency surface (scientific computing stack, reference data,
platform binaries) is far larger than the shell: if installing one operator dragged a whole
analysis dependency tree into the application, uninstall and upgrade would entangle each other.
Keeping the old entry names is the lowest-cost compatibility route: file locations can be tidied
up, but published hashes and saved pins must not stop working.

### 2. Lifecycle

This section unfolds in the time order of one real use: install a tree, make the library and
operators executable, edit a graph in a session, freeze one run into a capsule, prepare assets
exclusive to the machine, send the capsule to another tree, run and leave a trail, bring the
results back, upgrade and delete. Each subsection gives the structure diagram first, then writes
in six parts.

#### 2.1 Installing a tree

**Purpose.** Install one executable copy on a machine, with several copies able to coexist
on the same machine, not affect each other, and be deleted separately.

**Prerequisites and inputs.** An explicitly given install root (an empty directory or an existing
valid install root), one application artifact (a wheel or a desktop archive), one version name to
install, and an optional library manifest. The installer never guesses a default path: if
`--prefix` is not written, nothing is installed.

```text
<install root>/
├── versions/<version>-<tree_fp>/  one tree per install, any number may coexist
│   ├── operon/             application code
│   ├── slots/<slot_abi>/<slot_version>/   runtime slot (exported symbols and occupancy marker)
│   ├── installation.json   this tree's identity: tree_fp, version, install_uuid, payload_sha256
│   └── ...
├── root/                   fixed root: shared across versions, cleared only by uninstall
└── workspace/              user data, sibling of root/
```

**Actions.** Five steps in a fixed order: unpack into `versions/.staging-<random>/` → verify the
artifact and the slot ABI → atomically rename to `versions/<version>-<tree_fp>/` → write the
registry and the tree's `installation.json` → print `tree_fp` and how to select it (`--tree`).
An install only appends a tree and changes no existing tree: the registry has no `current`
pointer and no `active` flag.

**Several trees.** Any number of trees may coexist, including several of one version:
identity is `tree_fp` (`"tf-" + sha256(root fingerprint + "\n" + version + "\n" +
installed_at)[:32]`, with `installed_at` in UTC microseconds). The root fingerprint is
computed from the root path and the root ID together, and the gateway and its trees share that
one root identity; the directory is `<version>-<tree_fp>`. Reinstalling the same payload is no
longer deduplicated: it installs a new tree (a different timestamp), and the trees are equally
usable and never overwrite each other. Trees may run at the same time, each with its own lease
and endpoint `run/<tree_fp>.json`, and one gateway serves several trees. Wherever a tree must be
chosen it is passed explicitly as `--tree <tree_fp>`: optional when only one tree exists,
otherwise a 422 `tree_required` lists the candidates, and an unknown fingerprint returns
`tree_unknown`.

**Protocol constraints** (draft PROVISION-v1; unfrozen parts are
marked pending):

- A version tree directory cannot be overwritten in place: when a tree with the same name
  already exists, the install is refused rather than deleted and reinstalled.
- A failed install must clean up `staging` and must leave no registry entry; half a tree and half
  a registry entry are both illegal states.
- `root/` is only read during install and tree deletion; it is not replaced and not deleted. The
  only thing that deletes it is uninstall.
- Install does not move any existing data into `workspace/`; workspace contents are produced only
  by the user and by runs.
- Everything in the tree other than `workspace/` is read-only to the runtime.

**Artifacts and observable results.** A bootable tree, and one record in `trees.json` that
agrees with the tree's `installation.json` `tree_fp`. `operon tree list` lists every tree and
has no "current" column; `operon doctor` restates these four layers read-only, and `--repair`
rebuilds only rebuildable things (registry, documentation, caches), moves no user data, and
does not change `tree_fp`.

**Failures and recovery.**

- Artifact digest or slot ABI verification fails: the install aborts, `staging` is cleaned
  up, no registry entry is added, and existing trees are unaffected.
- A collision from two installs in the same microsecond: the installer advances the recorded
  timestamp by microseconds, so two distinct trees still result.
- A same-name directory already exists without a registry record: the install is still refused
  (`tree_exists`) rather than deleted and reinstalled.
- Interrupted mid-install: the leftover `staging` is reported by the read-only self-check,
  and a reinstall is possible after cleanup; the registry is written only after the atomic
  rename.
- Insufficient directory permissions: pre-checked before install, so failure happens before
  the disk is touched.
- Deleting a running tree: refused by default (`tree_in_use`); `--force` deletes it with a
  warning and does not take responsibility for the in-flight run.

**Why it is this way.** The tree is the unit that can be replaced as a whole: an upgrade is
"install a new one and select it explicitly", so a failed upgrade falls back to the old tree
naturally, with no rollback script and no "current tree" pointer that can drift. The fixed
root is excluded from replacement and deletion because what it holds stays valid across
versions (proxy binaries, caches, licenses); were it deleted along with a tree, every tree
would break at once.

```
<install root>/
├── versions/<version>-<tree_fp>/   version tree: code, libraries, registry, installation.json
├── workspace/                      workspace
├── root/                           fixed root: shared across versions, cleared only by uninstall
├── state/                          installation records, managed-pool admission
└── trees.json                      tree registry: {"schema":"operon-trees/1","trees":{tree_fp:record}}
```

Full text: `docs/design/protocols/PROVISION-v1.zh.md` (draft; canonical English text `PROVISION-v1.md`, Chinese translation `PROVISION-v1.zh.md`); the list below keeps only must, forbidden and failure codes.

- Must: `root/` is shared across versions and untouched by tree deletion; slots ship inside
  trees at `versions/<version>-<tree_fp>/slots/`, never at the root.
- Must: tree identity is `tree_fp` only — the resolver reads `installation.json` inside the
  tree and must never infer identity from the directory name.
- Migration: an existing old `tree_fp` in the registry keeps its original value and is never
  recomputed; only new installs use the root fingerprint and the installation timestamp.
- Must: a tree record holds only identity and install facts
  (`tree_fp`/`version`/`install_uuid`/`payload_sha256`/`root_fp`/`installed_at`; the same value
  is also emitted as `machine_fp` for older readers); `state`/`current` fields are forbidden,
  and any `state`/`current` read from an old record is discarded.
- Must: `workspace/` sits beside `versions/`; the installer only creates an empty directory
  and must not move, read or delete existing data.
- Forbidden: mutual exclusion between trees of one version (any number may coexist and run
  together); creating a second `root/` inside a version tree; reducing the root identity to a
  single machine identifier (the root fingerprint must contain both the root path and the root
  ID).
- Must: an install root is recognized only when both `trees.json` and `root/installation.json`
  exist; otherwise treat it as new.
- Must: unpack to staging → verify → atomic rename → register; every write is "temp file →
  fsync → read back and compare → rename", and a failure leaves no half tree.
- Delete: any tree must be deletable except one that is running (`tree_in_use`), including
  the last tree; `--force` deletes a running tree with a warning; deletion re-elects nothing
  and changes no pointer.
- Uninstall: removes the whole install root, requires that nothing runs, and
  `--keep-workspace` keeps only `workspace/`.
- Self-check is read-only and reports ok/degraded/broken (exit codes 0/1/2); `--repair` fixes
  only rebuildable items, staging first and swapping atomically.
- Failure codes: `install_path_conflict`, `install_root_corrupt`, `tree_in_use`,
  `tree_required`, `tree_unknown`.



#### 2.2 Library and operators: from declaration to executable

**Purpose.** Turn an operator from source code into something that "can be found by the canvas,
referenced by a graph, validated at commit, loaded by the executor", and make this step
repeatable on an offline machine.

**Prerequisites and inputs.** A library source directory in which every operator has four parts:
implementation code, a params JSON, Markdown adjacent to the code, and an asset plan
(`<module>.asset-plan.json`). The params JSON is the
only authorization source: any tunable parameter appearing in code must be declared in the JSON;
anything absent from the JSON is treated as a default at runtime, and the default must agree with
the code.

```text
operon_library/<name>/<version>/
├── operators/<operator_id>/
│   ├── impl.py           implementation (imports the whitelist only)
│   ├── params.json       parameter schema and defaults
│   ├── <name>.md         documentation adjacent to the implementation
│   └── asset-plan.json   asset plan (part of the publish unit; packaging fails if missing)
└── readers/<reader_id>/  same structure, kind=reader
```

**Actions.** Four paths share one reading: source directory → packaged into `.whl` → installed
into some tree's library area → the scanner reads declarations and computes
`code_sha`/`declaration_sha`/`execution_sha` → the registry generates the index and documentation
routes. The canvas takes operators from the registry; when a graph references an operator it
stores the pin (three digests + target slot), not the code.

**Protocol constraints** (OPERATOR-SDK-v4, draft LIBRARY-WHEEL-v1):

- `definition` must be a literal: the scanner does not execute module top-level code, it reads
  only the AST and the text.
- If the params JSON and the literal disagree, or a documentation path escapes its bounds, the
  operator is rejected at scan time and does not enter the registry.
- The install surface accepts only `.whl`; a whole-library zip is refused (`422 wheel_required`).
- A `.whl` payload must carry `assets/<id>.asset-plan.json`; installation registers it as a library-origin plan (`origin.kind=library`), so importing a library also registers its assets.
- A library is tagged `library-v<version>` and is immutable after publication; an application
  release records the exact library source it was built with.
- Only 4.0 declarations run: `protocol_version` must be 4; anything else neither enters the
  registry nor reaches the run path.

**Artifacts and observable results.** Registry entries (operator id, digests, slot requirements,
parameter schema), documentation pages under `docs/operators/`, and a minimal install set
sliceable by library. The current reference library is 3.0.0: 1079 operators, 111 Readers, 7
providers.

**Failure and recovery.**

- Illegal declaration (non-literal, schema mismatch, documentation path escape): the operator is
  rejected at scan time, and the other operators register as usual.
- Digest mismatch: when a registry entry and the disk disagree, staleness is reported and a
  rebuild makes them agree.
- Same name, different versions: they coexist at different paths in the tree, and a graph selects
  by pin, not by "latest".
- Whole-library zip install: the install surface refuses it (`422 wheel_required`) and accepts
  only `.whl`.
- Missing dependency: checked per PEP 440 when installing the library; a missing dependency
  refuses the install.

**Why it is this way.** The declaration must be statically readable because the registry has to
build an index without executing any third-party code: once dynamic declarations are allowed,
`operon registry` amounts to running the entire library. Libraries and operators have independent
versions and tags because their frequency of change and their risk both differ from the
application shell; pinning the library inside the application version would force an operator fix
to upgrade the whole application.

```
operators/<name>/<version>/
├── <name>.py            literal declaration: OPERATOR = {...}
├── <name>.json          parameter schema (separate)
└── <name>.md            node-side document (adjacent)
```

Full text: `docs/design/protocols/OPERATOR-SDK-v4.zh.md` (English original: OPERATOR-SDK-v4.md); the list below keeps only must, forbidden and failure codes.

- Must: `protocol_version = 4` and `protocol_revision = "4.0"`; every operator carries an adjacent `<module>.asset-plan.json` and a `required_assets` list (may be `[]`).
- Forbidden: a declaration whose `protocol_version` is not 4 entering the registry or the run path.
- Invariant: descriptor shape, `PackageDescriptor`, parameter-schema validation, `code_sha`/`declaration_sha` and Reader routing are unchanged from 3.7.
- Failure: a declaration whose version and revision disagree is rejected; a publication missing its adjacent plan or an id is rejected.

```
<name>-<version>-py3-none-any.whl
└── operon_library/<name>/<version>/
    ├── library.json        library metadata: name, version, api, requirements
    ├── RECORD              file list with per-file digests
    ├── operators/<op>.py   operator declaration (code + params JSON + Markdown)
    ├── readers/<r>.py      Reader declaration
    ├── templates/          template routes
    └── docs/               documentation slices shipped with the library
```

Full text: `docs/design/protocols/LIBRARY-WHEEL-v1.zh.md` (draft; canonical English text `LIBRARY-WHEEL-v1.md`, Chinese translation `LIBRARY-WHEEL-v1.zh.md`); the list below keeps only must, forbidden and failure codes.

- Must: `.whl` is the only distribution unit; exactly one top-level `operon_library/<name>/<version>/`, with `name`/`version` matching `library.json`.
- Must: every `RECORD` entry is verified and any mismatch rejects the install; install = verify → stage → atomic rename → write the registry entry.
- Forbidden: overwriting a published version; the tag must be exactly `library-v<version>`; upgrading the application never upgrades libraries.
- Failure codes: `library_record_mismatch`, `library_api_unsupported`, `library_conflict`, `library_requires_unsatisfied`.

```
catalog.json
├── libraries[]   {name, version, api, operators[], docs[]}
├── operators[]   {name, library, version, inputs, outputs, params, summary}
└── docs[]        {id, title, path, library, anchors[]}
```

Full text: `docs/design/protocols/OPERATOR-CATALOG-v1.zh.md` (draft; canonical English text `OPERATOR-CATALOG-v1.md`, Chinese translation `OPERATOR-CATALOG-v1.zh.md`); the list below keeps only must, forbidden and failure codes.

- Must: the catalog is generated from installed libraries and operator declarations, idempotently (same input, same bytes); it is read-only and takes no part in install or execution.
- Forbidden: hand-writing the catalog or merging several sources; readers locate entries by `name` and must not depend on array order.
- Invariant: when the catalog and the installation records disagree, the records win and the catalog is rebuilt.


#### 2.3 Graph: the editable object in a session

**Purpose.** Turn "which operators, in what order, with what parameters" into data that can be
validated, committed, and kept for the long term, rather than a procedure only its author can
restate.

**Prerequisites and inputs.** One session (with a revision number), nodes already placed on the
canvas, each node bound to one operator and its parameters, and typed edges between nodes. Graph
validation inputs also include the registry's current state and the target tree's slot ABI.

```text
operon.graph/1  (schema_version 2 | 3)
├── format / schema_version
├── nodes[]
│   ├── id
│   ├── operator       operator id (registry key)
│   ├── params         values saved this time (not defaults)
│   ├── pin            code_sha / declaration_sha / execution_sha / slot_abi
│   └── position       used by the canvas only
└── edges[]
    ├── from / to
    └── port           typed port (mismatch is refused)
```

**Actions.** Editing happens in the session; every change increments the revision number and is
committed as one undoable transaction (the canvas write and the undo stack are the same
transaction, so it cannot be changed only halfway). Saving does three things in order: compute
node pins → validate edge types → write the session's independent parameter JSON. Execution is
not a property of the graph: the graph itself contains no run state, and a run is started as a
separate step by the commit action.

**Protocol constraints** (GRAPH-v1):

- `format` must be `operon.graph/1`, and `schema_version` accepts only 2 and 3; otherwise
  `graph_format_unsupported`, refusing to load rather than doing its best to guess.
- Parameter values are never replaced by current defaults: the graph stores the values as saved,
  and after an operator upgrade the old values still execute as the old values until the user
  explicitly changes them.
- A pin matches execution identity rather than the descriptor: changing only documentation does
  not make saved graphs mismatch; swapping the wheel, changing dependencies, or changing the slot
  ABI must explicitly mismatch.
- An edge must land on ports declared at both ends, and a type mismatch is refused; "implicit
  conversion" does not exist.
- A node can reference only operators that exist in the registry; a one-off script is not a legal
  node.

**Artifacts and observable results.** A graph that can be saved, exported, and committed; a stable
list of node pins; at commit, a deterministic execution plan resolved from the pins.

**Failure and recovery.**

- Unsupported format or version: `graph_format_unsupported`, refusing to load.
- Port type mismatch: refused when connecting, never written to disk.
- Reference to a nonexistent operator: the missing operator ids are reported at load time.
- Missing assets or platform mismatch at commit: 409 `resource_missing` plus the four missing
  arrays.
- Concurrent write: when the revision number does not match, the whole transaction is refused
  with no merging.

**Why it is this way.** The graph stores values rather than references because "what came out
last time" must be reproducible, while defaults drift with upgrades. A pin covers only execution
identity because a documentation change must not invalidate every saved graph in the library;
counting the descriptor in the identity would mean every typo fix requires users to redraw.

```
graph.json
├── nodes[]       nodes: id, operator pin, parameter references
├── edges[]       edges: source port → target port (types must match)
└── resources[]   resource declarations: assets, environments, platforms
```

Full text: `docs/design/protocols/GRAPH-v1.zh.md` (English original: GRAPH-v1.md); the list below keeps only must, forbidden and failure codes.

- Must: the envelope sets `format = "operon.graph/1"`; writing emits the envelope form and `graph_sha256` is the canonical JCS digest.
- Must: operator nodes carry the binding triple `{operator, library, library_version}`; the strict gate runs at the HTTP/API boundary, not inside the compiler.
- Forbidden: putting execution, capsule, asset, receipt or operator-ABI rules into a graph document.
- Failure codes (all 422): `graph_format_unsupported`, `graph_schema_invalid`, `graph_binding_required`, `operator_unknown`, `operator_ambiguous`, `library_not_installed`, `library_version_mismatch`, `graph_digest_mismatch`.
- Status: implemented (2026-12-11) and not part of the five signed frozen protocols; the machine-readable schema is `graph-v1.schema.json`.


#### 2.4 Capsule: turning one run into pure data

**Purpose** A capsule fixes one run into a directory tree that can be recomputed byte by byte:
the plan tree is fixed at the moment of packaging, and the run tree only grows with execution.
All digests are derived from content and carried by no file, so the same data gets the same
`capsule_id` on any host and at any unpack path, and identity needs no central registry to vouch
for it.

A capsule carries its own slot requirements: `ecosystem` states the slot ABI,
`min_slot_version` and SDK digest, so a run neither needs nor allows an external slot version;
one "run" of a graph therefore packages a capsule automatically and then follows the plan and
instruction path of §2.6.

**Prerequisites and inputs**

- A ready plan directory: `manifest.json`, `graph.json`, `inputs/**`, `operators/**`,
  `environment.lock.json`, and `params/**`.
- Each operator step's declaration: `operator_sha256`, `params_sha256`, `inputs_sha256`, and
  `effects` in the operator directory (`pure`/`idempotent`/`external`).
- The target slot's `slot_abi`, `min_slot_version`, and `required_sdk_sha256`.
- The dependencies and resource ids declared by the environment lock, used to generate
  `required_dependencies` and `required_resources`.
- One registered admission expectation: `slots[]` taken from the build parameters, for the
  receiver to compare against local admission.
- A writable control area `<workspace>/.studio/capsules/`, where identity records and transfer
  digests land.
- An optional deterministic archive; it is only a transfer form, not the capsule itself.

**Actions**

1. Tidy the plan directory, confirm it contains no control-area file such as
   `.operon/control.json`, then run `operon capsule build <plan_dir>` (`operon/capsule/cli.py:106`).
2. Normalize every relative path per CAPSULE-PATH-v1, refusing links, devices, ADS, trailing dots,
   and trailing spaces (`operon/capsule/paths.py:56-80`).
3. Scan the plan tree, concatenate each `path\0type\0mode\0sha256` in path byte order, and take
   SHA-256 to obtain `plan_sha256` (`operon/capsule/digest.py:116`).
4. Derive `capsule_id = "sbx1_" + plan_sha256` from `plan_sha256`, generating it when needed and
   not writing it back into the manifest (`operon/capsule/build.py:22-25`).
5. Atomically write the identity record `<workspace>/.studio/capsules/<capsule_id>/identity.json`
   (`operon/capsule/identity.py:47`; for the address rules see `operon/capsule/verify.py:66`).
6. When assets are needed, declare before use: `operon capsule asset-plan` outputs the asset
   requirements of that capsule (`operon/capsule/cli.py:152`).
7. Across machines, `operon capsule export` exports an archive and registers `archive_sha256`;
   after arrival `operon capsule import` writes it to disk (`operon/capsule/cli.py:125-134`).
8. Before execution, pass four checkpoints: identity record, manifest structure, paths and
   encoding, per-step digests, then `operon capsule run` (`operon/capsule/cli.py:156`).
9. To take the results away, `operon capsule repack` produces a result capsule
   (`operon/capsule/cli.py:142`).

**Protocol constraints**

- `capsule_id` must equal `"sbx1_"` plus `plan_sha256` (lowercase hex), constrained by
  `^sbx1_[0-9a-f]{64}$`; a mismatch with the recomputed value is `capsule_manifest_invalid`
  (CAPSULE-MANIFEST-v1 §2–§3).
- `manifest.json` must not carry `capsule_id`, `plan_sha256`, `content_sha256`, `archive_sha256`,
  or any digest of itself: identity rests on derivation, not on self-description
  (CAPSULE-MANIFEST-v1 §2).
- The five digests must each keep one job: `plan_sha256` fixes identity, `content_sha256` is for
  observation, `archive_sha256` describes only transfer bytes, `tree_sha256` records checkpoint
  progress, and `step_sha256` records a single-step resume point (the Authority column of
  CAPSULE-MANIFEST-v1 §2).
- The two trees must be kept apart: `runs/**` and `tmp/**` belong to the run tree;
  `.operon/control.json` and `.operon/locks/**` belong to the control area and do not enter the
  capsule (CAPSULE-MANIFEST-v1 §1).
- The signed receipt chain must not be packed into the capsule: the anchor stays on the executor
  at `data/history/runs/<run_id>/`, and the run tree carries at most one unsigned copy
  `runs/<run_id>/receipt.json`, excluded from `tree_sha256` (CAPSULE-MANIFEST-v1 §1, §9).
- Paths must be recomputable on every platform: UTF-8 NFC, no NUL/backslash/drive letter/leading
  slash, components other than `.`/`..` and ≤240 bytes, total length ≤1200 bytes, Windows
  reserved names and trailing dots or trailing spaces always refused, and an NFC-casefold
  conflict refused (CAPSULE-MANIFEST-v1 §5).
- Only regular files and directories are accepted, and mode is normalized: files 0644,
  directories 0755, the executable bit does not enter identity; setuid/setgid/sticky are ignored
  and must not land (CAPSULE-MANIFEST-v1 §5).
- JCS canonical encoding must be used; a duplicate key is the error `manifest_duplicate_key`, and
  the latter value must not be taken (CAPSULE-MANIFEST-v1 §6).
- The archive must be only a transfer form: `plan_sha256` recomputed after unpacking must equal
  the sender's, and inequality is `capsule_identity_mismatch` (CAPSULE-MANIFEST-v1 §4, §6).
- The SDK must not be put into the capsule: the manifest records only `required_sdk_sha256`, and
  when the receiver has no `sdk/` tree with the same hash it must answer `needs_slot`
  (CAPSULE-MANIFEST-v1 §7; REMOTE-CAPSULE-v1 §2).
- The whole package must be refused rather than a single step skipped: path violations
  `capsule_path_rejected`, abnormal returned content `capsule_content_violation` or
  `capsule_return_invalid` (CAPSULE-MANIFEST-v1 §4–§6, §9).
- The manifest must describe declarations only, not evidence:
  `required_slots`/`required_dependencies`/`required_resources` are derived from build-time
  parameters and the environment lock and are checked only at admission; sandbox initialization
  must not install anything on their basis (CAPSULE-MANIFEST-v1 §7).

**Artifacts and observable results**

- The capsule directory and the identity record `.../identity.json`, containing `trust`
  (`built-local`/`imported`/`returned`), `slot_abi`, `archive_sha256`, and `size`.
- `operon capsule show` prints the recomputed digests, `operon capsule list` lists local
  capsules, and `operon capsule open` hands it to the local preview.
- An optional `.capsule` archive; the result capsule's plan tree and `capsule_id` are unchanged,
  and the run tree comes with a copy of the receipt.
- The asset requirement list (the output of `operon capsule asset-plan`), consumed directly by
  `assets plan build --from-capsule`.
- The identity record is first written as `trust: "built-local"`; `import` writes `imported`, and
  a result capsule is recorded as `returned` on the receiving side; the three levels do not
  downgrade into one another (CAPSULE-MANIFEST-v1 §3, §9).

**Failure and recovery**


```
operon-capsule/
├── capsule.json          identity: capsule_id, plan digest, creator
├── graph.json            graph: nodes, ports, pins
├── operators/            operator slices used (by id + version)
├── inputs/               input reference manifest
├── assets/               asset-plan.json and materialized files
└── runs/<run_id>/           run tree: results, receipts, logs
```

Full text: `docs/design/protocols/CAPSULE-MANIFEST-v1.zh.md` (English original: CAPSULE-MANIFEST-v1.md); the list below keeps only must, forbidden and failure codes.

- Must: two trees (immutable plan tree, mutable run tree) plus a control area; exactly five digests, and `capsule_id = "sbx1_" + plan_sha256` is derived, never stored.
- Forbidden: self digests or `capsule_id` inside `manifest.json`; the `.sha/` directory (abolished); symlinks, hard links, devices, ADS, reserved names or `..` in the plan tree.
- Must: CAPSULE-PATH-v1 — NFC, casefold-unique, constant file mode 0644 and directory 0755, so digests are host-independent.
- Must: JCS encoding, duplicate keys are `manifest_duplicate_key`; digests are recomputed after import and return and a mismatch is rejected, never accepted "with a warning".
- Must: a result capsule keeps the plan tree unchanged and returns the run tree; `runs/<run_id>/receipt.json` is a delivery copy, not the anchor, and the capsule is `trust = "returned"`.
- Failure codes: `capsule_identity_mismatch`, `capsule_content_violation`, `capsule_return_invalid`, `capsule_path_rejected`, `manifest_duplicate_key`; a returned archive over 64 MiB is `archive_too_large` (HTTP 413).


#### 2.5 Assets: the machine-exclusive asset store

**Purpose** The asset store is each host's own read-only base: the signed manifest arrives first
and entries are materialized later, and at run time bytes are read by sha instead of being
downloaded during the run. The bytes of the same environment generation are always reproducible,
and changing environment modifies no capsule already packaged or running.

**Prerequisites and inputs**

- A frozen asset manifest `asset-manifest/1` and a keyring (`assets/keys.json`, multiple keys,
  revocable).
- The anti-rollback floor `assets/floor.json`, recording the accepted `{seq, key_id}`.
- The asset store root: by default `Operon-assets/` as a sibling of `APP_ROOT`
  (`operon/assets/store.py:39`).
- The environment lock and run leases: they give entries their reference counts and the basis for
  the `asset_in_use` determination.
- Optional sources: a capsule declaration, the environment lock, or a local directory and an
  HTTP mirror with verified sha (allowlist).
- Platform tags (`win-x64`/`linux-x64`/`darwin-arm64`/`any`) and the entry source list.

**Actions**

1. Derive the plan from the environment lock: `operon assets plan build --manifest ... --keyring
   ... --lock <env.lock> --out <plan>` (`operon/cli.py:412-421`).
2. It can also be derived from a capsule declaration: `operon assets plan build --from-capsule
   <staged dir>` (`operon/cli.py:417`).
3. Verify the manifest: Ed25519 signature, the `expires_at` window, and `seq` monotonicity
   against the floor; the failures are `manifest_signature_invalid`, `manifest_expired`,
   `manifest_stale` respectively (`operon/assets/manifest.py:194`).
4. Check interpreter entries: standalone CPython is pinned, `uv` must not appear at run time,
   otherwise `asset_uv_forbidden` (ASSET-MANIFEST-v1 §3 "entry types").
5. Before downloading, pre-check quota and free space; exceeding either raises
   `asset_quota_exceeded` (`operon/assets/store.py:53-60`).
6. Materialize per entry into
   `Operon-assets/<interpreters|dependencies|resources>/<id>-<version>`
   (`operon/assets/store.py:46-51`), comparing each archive's sha before unpacking
   (`operon/assets/materialize.py:109`).
7. When unpacking, refuse duplicate members, links, devices, out-of-bounds members, and
   over-limit expansion (`operon/assets/materialize.py:31-101`).
8. After materializing, scan `.pth`, `sitecustomize.py`, `usercustomize.py`; a hit on an
   undeclared path is `asset_untrusted_content` (`operon/assets/store.py:27`).
9. Inject the capsule's operator plan and shared assets into the local library: `operon assets
   plan inject --from-capsule <dir>` or `--from-library` (`operon/cli.py:431-436`;
   `operon/assets/inject.py:160`).
10. Cleanup follows reference counts: `operon assets gc` clears only entries whose count is zero
    and which are past the retention window (`tests/test_assets_gc.py`).
11. Mirror downloads rotate sources in allowlist host order: each URL carries its own `sha256`
    and `size`; if the first bytes do not match the source is rotated, and if all sources are
    exhausted with a mismatch it is `asset_sha_mismatch` (`operon/assets/install.py:138`).
12. When rotating keys, first publish the manifest with the new `key_id`, then write the old key
    into `revoked_keys`; the shipped `assets/keys.json` is read-only, so rotation needs no code
    change (ASSET-MANIFEST-v1 §2).

**Protocol constraints**

- The asset store must be placed in a machine-exclusive directory outside `APP_ROOT`
  (`Operon-assets/` or `%LOCALAPPDATA%\Operon\assets`) and shared with runs read-only; operators
  must not write back into the store (ASSET-MANIFEST-v1 §1, §4).
- The asset store must not be called pool: the asset surface is the HTTP `assets`
  (`/api/v1/assets/...`) and `operon assets`, while `/api/pool` and `operon_pool_*` are left to
  compute scheduling

  (ASSET-MANIFEST-v1 §1; cf. `operon/action_registry.py:272-281`).
- Signatures must be verified before materialization: run Ed25519 verification over `JCS(envelope_without_signature)`, and anything that does not pass it yields `manifest_signature_invalid`; downloading before verifying is forbidden (ASSET-MANIFEST-v1 §2).
- Expiry and rollback must be rejected: `expires_at - issued_at` must not exceed 30 days, a `seq` below the floor yields `manifest_stale`, and an unknown or revoked key yields `manifest_key_unknown` (ASSET-MANIFEST-v1 §2).
- Links and modes must be decided by the manifest: `mode` defaults to `copy`, and `symlink` applies only to `kind:"resource"` and only when the manifest declares it; the target realpath must stay inside the library root, an escape yields `asset_link_escape`, and a target sha mismatch yields `asset_link_invalid` with no half-tree published (ASSET-MANIFEST-v1 §3).
- Every entry must carry `size` and `sha256`; after landing on disk the bytes are compared one by one, and a mismatch yields `asset_sha_mismatch` (ASSET-MANIFEST-v1 §2, §4).
- Calling `uv` at runtime is forbidden: the interpreter and dependency layers are pinned, the lock records `interpreter_sha256` and the bundle sha, and `uv` appearing on an execution path yields `asset_uv_forbidden` (ASSET-MANIFEST-v1 §3).
- Environment generations must be immutable: the manifest and bytes of a published generation must not be rewritten; changing environments only produces a new generation, and running leases continue on the generation they are bound to (ASSET-MANIFEST-v1 §4, §5; `operon/environment_store/service.py:73`).
- Entries still referenced by environment locks, run leases, or pinned capsules must not be deleted; such an uninstall must return `asset_in_use` (ASSET-MANIFEST-v1 §5).
- No new entry may be created before its bytes are confirmed: GC clears only entries with zero references that are past the retention window, an ENOSPC halfway leaves only a resumable partial, and a "valid" entry never appears because of a partial download (ASSET-MANIFEST-v1 §5).
- A manifest is immutable as soon as it is published: different bytes under the same `seq` count as a signature mismatch, and changing an entry requires a new `seq` (ASSET-MANIFEST-v1 §2).

**Artifacts and observable results**

- The read-only entries under `Operon-assets/` and the `asset-index/1` index (`operon/assets/store.py:30`).
- The asset plan JSON and the readiness report `readiness_report` (`operon/assets/install.py:252`).
- Visible over HTTP: `GET /api/v1/assets/plans`, `GET /api/v1/assets/plans/{identifier}`, `POST /api/v1/assets/plans` (`operon/action_registry.py:272-281`; implementation in `src/web/asset_plan_api.py:136`).
- Entry install/verify/preflight routes: `/api/v1/assets/{status,install,preflight,verify}` (`operon/action_routes_generated.py:146-151`).
- Not-ready entries and missing dependencies are exposed by `missing[]` in `readiness_report`, and installation decides from it whether to continue (`operon/assets/install.py:252`).

**Failures, recovery, and current state**


```
asset-plan.json
├── entries[]     entry: logical name, source, digest, mode (copy/link)
└── per-entry state: ready | missing | mismatch | stale
```

Full text: `docs/design/protocols/ASSET-MANIFEST-v1.zh.md` (English original: ASSET-MANIFEST-v1.md); the list below keeps only must, forbidden and failure codes.

- Must: the manifest is Ed25519-signed and JCS-encoded; `expires_at - issued_at <= 30 days`, `seq` strictly increases and a published manifest is immutable; `assets/floor.json` blocks rollback.
- Forbidden: calling the offline asset store a "pool" (that name belongs to the compute scheduler); invoking `uv` at run time (`asset_uv_forbidden`).
- Must: materialized assets are read-only; links are allowed only for `kind:"resource"` and must resolve inside the asset root — an escape is `asset_link_escape`.
- Must: collection is by reference count; an asset referenced by an environment lock, a running lease or a capsule must not be deleted (`asset_in_use`).
- Failure codes: `manifest_signature_invalid`, `manifest_stale`, `manifest_expired`, `manifest_key_unknown`, `asset_sha_mismatch`, `asset_untrusted_content`, `asset_quota_exceeded`.


#### 2.6 Plans and instructions: users face trees, the gateway schedules

**Purpose** Users operate on trees: pick a tree, hand it a task. A task is expressed in two
forms — a **plan** (a long-lived, reusable declaration) and an **instruction** (a one-shot,
small request). A tree publishes its plans to the gateway, a client sends instructions to the
gateway, the gateway validates, selects a tree and dispatches; the executor returns a
**one-shot response** and keeps the long-lived result in its own run directory. Trees are not
interconnected: the gateway is the only external egress and the only scheduler.

**Premise: every root always has a gateway.** A gateway is not optional: "not configured" does
not mean "no gateway" — with no configuration `gateway_command()` returns
`[sys.executable, "-m", "operon", "gateway", "serve"]`, and `OPERON_GATEWAY_COMMAND` or the
profile key `pool.gateway_command` may only override the launch argv, never cancel the role.
`ensure_gateway` starts the process on demand inside `gateway.lock`; at most one process per
root exists at a time (`gateway.json` records pid/pgid), and a second concurrent call gets the
same pid without spawning. After a crash or kill the next `ensure_gateway` cleans the stale
record and restarts. When idle longer than `idle_seconds`, the watchdog retires the instance,
but retirement only deletes the process record (`state: stopped`); the next access starts a
fresh one. The gateway is **stateless**: plans live in the PlanStore and run state lives in
trees, so a restart loses neither; `root_fp` is derived from the gateway root and is stable
across restarts, while `instance_id` is new per start. The gateway binds loopback only
(`127.0.0.1`/`localhost`/`::1`); a non-loopback bind is `gateway_config_invalid`. Trees, Studio
and the CLI never listen, and cross-host transfer is carried only by peer gateways. See
GATEWAY-v1.

**Prerequisites and inputs**

- A registered and trusted gateway (the local root by default): `POST /api/v1/remotes`, `.../{key}/connect`, `.../{key}/trust` (`operon/control_api.py:628-643`).
- Slots on a tree: `versions/<version>/slots/<abi>/<slot_version>/`, with ABI and version fixed when the tree or slot is installed (§2.1).
- A slot inventory on the gateway: it records `tree_fp`, `slot_abi`, `slot_version`, `sdk_sha256` and readiness, and owns no slot.
- A plan store (PlanStore) on the gateway: a map from `(tree_fp, scope)` to multiple plan versions.
- The capsule's `ecosystem` declaration: slot ABI, `min_slot_version`, SDK digest (§2.4).
- An idempotency key and a TTL clock for instructions.

**Model: plans.** A plan is a long-lived object, immutable once published, identified by
`plan_id` plus `sha256`. It belongs to the tree that published it; one `(tree_fp, scope)` may
hold several versions at once, the latest is used by default, and an instruction may pin a
particular sha; past its TTL a plan is `plan_stale`. Three scopes by use:

- `asset`: asset manifests and materialisation order (§2.5).
- `capsule-init`: the inputs and slot requirements for packaging a finished plan into a capsule.
- `capsule-run`: the slot version and asset bindings needed to run a capsule.

**Model: instructions.** An instruction is a one-shot small request (≤ 4 KiB) that references
`plan_id` and `sha256`; the gateway validates ownership and freshness, selects a tree and
dispatches. Execution returns a one-shot response (synchronous JSON); the same idempotency key
resubmitted within 24 hours replays that response and does not execute again.

**Model: a response is not a receipt.** A response is the synchronous answer to this request
(accepted, rejected, or a result reference); a receipt is the executor-side long-lived file
`runs/<run_id>/receipt.json`, which lives with the result capsule and the run directory, is
written by the executing tree and fetched read-only by the owner (§2.7). A response never
enters `runs/` and produces no receipt.

**Model: slots belong to trees.** A slot is installed in a tree, and choosing a slot is the
tree's own business; the gateway only records an inventory and uses it to match instructions
and plans. Hence "pin a slot version" is something the packaging path can do, while "pin an
executing tree" is something neither path can do.

**The two paths.**

| Item | Packaging (`capsule-init`) | Running (`capsule-run`) |
| --- | --- | --- |
| Default gateway | the local root | the local root; may be changed |
| Pin a slot version | allowed | **not allowed**; the requirement comes from the capsule's `ecosystem`/`slots` |
| Pin a tree | **not allowed** | **not allowed** |
| Who selects the tree | the gateway, by the pinned version | the gateway, by the capsule's requirements |
| No match | `no_capable_tree` with available versions, "install more trees" | `no_capable_tree` |

Packaging across gateways is allowed but discouraged: the inputs cross the network, and the
loss outweighs the gain.

```mermaid
flowchart LR
  C[Client] -->|instruction| G[Gateway]
  T[Tree] -->|publish plan| G
  G -->|packaging capsule-init| P[root tree, matched by version]
  G -->|running capsule-run| E[tree chosen from the slot inventory]
```

**Sequence**

```mermaid
sequenceDiagram
    participant C as Client
    participant T as Tree
    participant G as Gateway
    participant E as Executor
    T->>G: publish plan (plan_id + sha256, scope, TTL)
    Note over G: PlanStore records it; several versions per (tree, scope)
    C->>G: instruction (plan_id + sha256, <= 4 KiB, idempotency key)
    G->>G: check ownership and freshness (plan_stale)
    G->>E: select a tree from the slot inventory and dispatch
    E-->>G: one-shot response (accepted / rejected / result reference)
    G-->>C: response
    Note over E: long-lived result written to runs/<run_id>/receipt.json
```

**Actions**

1. A tree publishes a plan: `PLAN-PUBLISH-v1` submits `plan_id`, `sha256`, scope, TTL and ownership; the gateway writes the PlanStore and returns the record.
2. A client sends an instruction: small JSON carrying `plan_id`, `sha256` and an `idempotency_key`; over 4 KiB is `instruction_payload_too_large`.
3. The gateway validates: the plan exists, ownership matches, the sha matches, it has not expired, and the instruction is within bounds; otherwise it rejects without changing gateway state.
4. The gateway selects a tree: it matches the slot inventory against the scope and the capsule/plan requirements; no match is `no_capable_tree` with available versions and missing items.
5. The executor runs: it advances locally under `RECEIPT-STATE-v1` and writes results into `runs/<run_id>/`; the gateway executes nothing.
6. Response: acceptance, rejection or a result reference is returned synchronously; failures carry stable failure codes.

**Protocol constraints**

- Must: a tree only "publishes plans and instructions" and opens no tree-to-tree connection; the gateway is the only external egress (§1.1; REMOTE-CAPSULE-v1 §2.1).
- Must: a published plan is immutable; several versions coexist per `(tree_fp, scope)`, the latest by default, and an instruction may pin a sha (PLAN-PUBLISH-v1).
- Must: an instruction is ≤ 4 KiB, carries `plan_id`, `sha256` and an idempotency key; a repeat within 24 hours replays the same response (INSTRUCTION-v1).
- Forbidden: pinning a slot version on the running path; the version comes only from the capsule's `ecosystem`/`slots` (§2.4; SLOT-ABI-v1).
- Forbidden: a user naming the executing tree; only the gateway selects (INSTRUCTION-v1).
- Must: response and receipt stay separate — a response is synchronous JSON, a receipt is produced only on the executor (§2.7; RECEIPT-STATE-v1 §2).
- Failure codes: `plan_not_found`, `plan_stale`, `plan_sha_mismatch`, `no_capable_tree`, `instruction_payload_too_large`, `idempotency_conflict`, `gateway_unreachable`.

**Artifacts and visible results**

- Plan record: `plan_id`, `sha256`, scope, TTL and owning tree.
- Instruction response: accepted / rejected / result reference, with failure codes.
- Receipt: `runs/<run_id>/receipt.json` on the executor (§2.7).

**Failures and recovery**

- Gateway unreachable: the client rejects and keeps the instruction, which the idempotency key lets it retry; there is no fallback to a direct tree connection.
- Gateway cannot start: `gateway_spawn_failed` / `gateway_exited`; the client keeps the request
  and retries, the next `ensure_gateway` restarts it inside the lock, and there is equally no
  fallback to a direct tree connection.
- Plan expired: `plan_stale`; it must be republished, and the old version is never used silently.
- No matching slot: `no_capable_tree`, listing available versions and missing items, and suggesting that more trees be installed.
- Failure during execution: the response carries a failure code; the receipt keeps completed steps and resumes from the checkpoint next time (§2.7).

##### 2.6.1 Remote job ledger and runtime polling

While the application runs, `RemoteRuntime` (`operon/remote/runtime.py:308`)
polls in a background thread: every 20 seconds by default, overridable through
`operon.remote.poll_seconds` / `OPERON_REMOTE_POLL_SECONDS`. Each round walks the
configured remote connections (`RemoteManager` in `src/web/remote_service.py`)
and calls `connect()` first if a connection does not exist; a failed connection
records `unreachable` only, backs off exponentially at 30/60/120/240/300
seconds, and never blocks the thread or busy-waits. Polling calls only the
read-only `capsule_inventory` (`operon/remote/plan_service.py:497`), which
returns capsule ids, `plan_sha256`, import times and a run-status summary -- no
input bytes, outputs or file paths. Submitted jobs are recorded in
`<profile_dir>/remote-jobs.json` (the `RemoteJobLedger` at
`operon/remote/runtime.py:139`) with the fields `connection, job_id, capsule_id,
run_id, submitted_at, last_poll_at, status(submitted|running|awaiting_pull|pulled|failed|unreachable),
last_error, receipt_path`; writes go through a temporary file plus atomic
`os.replace`, an in-process lock serializes appends, and a corrupted file is
first quarantined as `remote-jobs.json.corrupt-<ts>` and then rebuilt. A remote
run that finishes is marked `awaiting_pull`; the same round calls
`capsule_archive` to pull it back and `remote_ops.fetch_capsule` imports it
locally with `trust="returned"`, verifies the plan/run digests, marks it
`pulled` and writes back `receipt_path`; on failure `awaiting_pull` and
`last_error` stay, the next round retries, and a successful pull is never
repeated.

Full text: `docs/design/protocols/REMOTE-CAPSULE-v1.zh.md` (English original: REMOTE-CAPSULE-v1.md); the list below keeps only must, forbidden and failure codes.

- Must: two channels — control RPC on its own connection and the `TransferStore` data channel; no new HTTP endpoint, and a capsule travels as resumable segments, never as one JSON message.
- Must: `capsule.accept` names `executor_tree_fp` (mandatory) and `node_id`; the one-shot token binds `session_binding = HMAC-SHA256(session_key, token_id || plan_sha256 || size)`, reuse is `accept_token_invalid`, and quota is reserved before the first segment.
- Must: ADAPTIVE-TRANSFER-v1 — single stream when `size < 32 MiB`, measured rate < 4 MiB/s or RTT > 300 ms; otherwise `segments = clamp(ceil(size / 64 MiB), 2, 8)`; an unsatisfiable plan is `transfer_plan_invalid` before the first segment.
- Forbidden: `tar.extractall`; symlinks, devices, ADS and PAX overrides are rejected; extraction limits are 200,000 entries, 4x uncompressed, ratio 100 and 1 GiB per file.
- Must: the returned plan digest must equal the submitted value or the capsule is `capsule_content_violation` and quarantined as untrusted; compatibility is decided by protocol major alone and an application-version difference never gates execution.
- Failure codes: `reservation_conflict`, `transfer_segment_mismatch`, `extraction_limit`, `needs_slot`, `needs_assets`, `holder_lost`, `cancel_unsupported`, `env_score_unsupported`.


#### 2.7 Execution and receipts

**Purpose** How a run advances in step units, where a receipt is produced and who writes it, from where the owner fetches it back read-only; and the boundary between runtime polling and the one-way channel.

**Preconditions and inputs**

- The capsule has been accepted: the plan tree is frozen under `workspace/capsules/<capsule_id>/`, `plan_sha256` is fixed, and nothing changes afterwards (`operon/capsule/service.py`).
- This run owns one run tree: `runs/<run_id>/`, where `run_id` is a globally unique UUIDv7 and the `run.json` schema is `capsule.run/1` (see §2.6.1).
- The executor's identity is in `trees.json`: `tree_fp` and `public_key_b64`; when the key is missing, a receipt can only be recorded as unverified, never as verified (Appendix B.7).
- Every child process of the tree is registered in `root/run/processes/<tree_fp>.json`, and after a crash `terminate_tree` cleans up by process group (Appendix B).
- The owner-side connection must be resolvable: `ensure_connection` at `operon/remote_ops.py:203` is called before any remote read, and an absent connection is an error.
- The owner may be offline during the run: the receipt stays in the executor's run tree for the next pull, and the executor can finish without the owner being online (REMOTE-CAPSULE-v1 §10).
- Only two kinds of results need receipts: job results and asset-install results; everything else is a query that the owner polls at runtime and does not go through the receipt channel.
- A response produces no receipt: a response is the synchronous JSON for this request, while a receipt exists only on the executor and lives with the result capsule and the run directory (§2.6).

**Actions**

1. Submit the run: `operon remote submit` enters `operon/remote_ops.py:404-497`, and the remote side answers through `run_capsule` in `operon/remote/plan_service.py:53-61`.
2. The executor creates the run tree and writes `run.json`; from then on all writes for this run land inside `runs/<run_id>/` (`CapsuleService.run` in `operon/capsule/service.py`).
3. Before each step starts, the declared input digests are verified; on a mismatch that step is not executed (RECEIPT-STATE-v1 §2; implementation in `operon/capsule/receipt.py`).
4. Each step's result appends one line to `events.log` and advances the cursor in `control.json` together with `epoch`/`head_seq`/`head_sha256` in `anchor.json` (`operon/run_history.py`).
5. Step boundaries are also checkpoints: `control.json` advances the commit cursor there, and after a process crash the run continues from that point (RECEIPT-STATE-v1 §3.1; `operon/run_history.py`).
6. When the run ends or fails, the receipt is exported: `write_run_receipt` at `operon/capsule/service.py:1924` writes `runs/<run_id>/receipt.json` with schema `capsule-run-receipt/1`, only under `runs/`, never under `plan/`.
7. Cancellation takes effect at a checkpoint: the holder writes `cancel_requested` between steps and then hands the capsule back as `cancelled` (REMOTE-CAPSULE-v1 §6); there is currently no matching route, see the last bullet.
8. The owner fetches the receipt: locally from `runs/<run_id>/receipt.json`, or from the gateway at `GET pool/receipts/<dispatch_id>` (an HTTP-only item, Appendix B).
9. Manifest-type information does not enter receipts: `poll_connection` at `operon/remote/runtime.py:431-455` connects first and then reads `capsule_inventory` (`operon/remote_ops.py:330-337`), retrying with backoff on failure.
10. Method names must be within the frozen execution-method list: `run_capsule`, `capsule_receipt`, `capsule_inventory`; a new method must enter the protocol before it enters the service (REMOTE-CAPSULE-v1 §4; `operon/remote/plan_service.py:53-61`).

**Protocol constraints**

- Required: `events.log` is append-only JSONL, and its only legal writer is the executor process; the owner only pulls read-only, and appending or writing back is forbidden (RECEIPT-STATE-v1 §1, §4; `operon/run_history.py`).
- Required: every line carries `seq`/`epoch`/`prev_sha256`/`sha256`/`signature`, and the first line's `prev_sha256` is 64 zeros; a truncated tail line is handled as truncation, not as a broken chain (RECEIPT-STATE-v1 §2; `operon/capsule/receipt.py:105-121`).
- Required: leases are issued by the executor application and scoped per sandbox rather than per machine, with fields `epoch`/`holder_id`/`executor_tree_fp`/`ttl_seconds`; takeover is legal only for an `interrupted` lease whose holder is already gone, and `epoch` must be atomically incremented (RECEIPT-STATE-v1 §5).
- On failure: a line whose `epoch` is lower than the anchor's must be rejected in full, reporting `receipt_stale_epoch` (RECEIPT-STATE-v1 §5); this code has no implementation in the current working tree, see the last bullet of this section.
- Required: recovery takes only the longest prefix that is "contiguous, with a complete hash chain, a legal epoch, and `seq <= head_seq`"; a tampered segment must be marked out and must not be silently re-run (RECEIPT-STATE-v1 §6; `operon/run_history.py`).
- Only job results and asset-install results need receipts: the authoritative copy is `runs/<run_id>/receipt.json` (`operon/capsule/service.py:1924`) or the gateway's `GET pool/receipts/<dispatch_id>`; if it cannot be pulled, fail or wait for the next round, and the executor must never call back, nor may the owner read the executor's receipt files in reverse.
- Capsule inventory/stock does not need a receipt: the owner polls the read-only RPC `capsule_inventory` at runtime, with a fixed state vocabulary of `prepared/running/completed/failed/cancelled` (`operon/capsule/run_model.py:1-10`); the method name is already registered in `operon/remote/plan_service.py:53-61` (the older report said "this item is not yet in the method table", the opposite of the current working tree, and anchors follow the working tree).
- Forbidden: treating a receipt as tamper-proof evidence. The capsule process shares an account with the executor, so receipts and indexes can be rewritten by the same account (appendix C.6 A5, A20).

**Artifacts and observable results**

- Run tree: `run.json`, `events.log`, `control.json`, `anchor.json`, `receipt.json` under `runs/<run_id>/`.
- Owner ledger: schema `remote-job-ledger/1` (`operon/remote/runtime.py:37`); jobs move between `awaiting_pull` and `pulled` (`:42-43`), and a failed pull stays in `awaiting_pull`.
- Visible lost-connection state: `mark_unreachable` marks only in-flight jobs, and jobs already `pulled` do not fall back (`operon/remote/runtime.py:281-283`); `last_poll_at` and `last_error` let the UI explain the connection state in one sentence (`:455`).
- Visible in Studio/UI: `capsule_inventory` results are displayed with a 5-second cache (`operon/remote/runtime.py:53`, `:567-575`).
- Consistent receipt readability: the local `receipt.json` and the gateway's `GET pool/receipts/<dispatch_id>` return the same schema `capsule-run-receipt/1`, with identical field names and semantics (Appendix B).

**Failures, recovery, and current state**


```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    running --> succeeded
    running --> failed
    running --> cancelled
    queued --> withdrawn
    succeeded --> [*]
    failed --> [*]
    cancelled --> [*]
    withdrawn --> [*]
```

##### 2.7.1 Runtime receipt pull

Receipts no longer depend on the caller staying inside `wait_receipt`: after
`remote submit`, even with nobody waiting, the runtime thread pulls the remote
receipt and result capsule back on a later poll and updates the ledger. When a
connection is missing, the submit entry point calls `ensure_connection` first
(`operon/remote_ops.py:203`) and reports `remote_unreachable` only if that
fails; remote handling such as asset-plan checks and downloads likewise
connects first and then reads the inventory, and a local cache miss leads to a
connection attempt rather than an immediate refusal. The offline test for this
path is `tests/test_remote_runtime.py` (fake client, inventory and archive; no
network).

Full text: `docs/design/protocols/RECEIPT-STATE-v1.zh.md` (English original: RECEIPT-STATE-v1.md); the list below keeps only must, forbidden and failure codes.

- Must: `events.log` is written by the executor tree only and readable by it only; the owner consumes only signed `receipt_delta`, verifying signatures and filtering on `origin == owner.tree_fp`.
- Must: each line is hash-chained and Ed25519-signed, `seq` starts at 1 and is contiguous; an append does an epoch CAS first (`receipt_epoch_conflict`) and uses `O_APPEND`, one `write()` and `fsync`.
- Must: step states follow the state table with legal predecessors; run-level lines carry `step_id: null`, never share a line with a step state, and no step line may follow a run-level final line.
- Forbidden: automatically re-running an `effects:"external"` step in `interrupted`/`recovery_required` (`resume_unsafe_effect`) unless `retry_unsafe` is passed explicitly.
- Failure codes: `receipt_unauthenticated`, `receipt_truncated`, `receipt_stale_epoch`, `receipt_signature_invalid`, `receipt_unknown_executor`, `receipt_origin_mismatch`, `lease_expired`, `state_transition_invalid`.

```
operators/<name>/<version>/
├── operator.json        declaration: name, version, slot version, param schema
├── implementation.py    entry implementation
├── <name>.md            node-side document
└── operon-slot.json     slot: ABI version, input/output signatures
```

Full text: `docs/design/protocols/SLOT-ABI-v1.zh.md` (English original: SLOT-ABI-v1.md); the list below keeps only must, forbidden and failure codes.

- Must: the `operon_slot` runtime and the `sdk/` slice are two namespaces that never merge; a slot must not import `src.web.*`, `operon.web` or any HTTP/UI module.
- Must: `step_worker` allows only stdlib, `operon_slot`, `operon_sdk`, modules resolvable inside the slice and modules from the environment; any other absolute import fails the step with `slot_abi_violation`.
- Must: the plan tree is materialized read-only (0444/0555), `runs/<step_id>/` is the only writable tree, and `memory.json` is untrusted data.
- Must: the SDK slice ships with the slot; when `sdk_tree_sha256` differs from the capsule's `required_sdk_sha256` the step is `needs_slot` with no fallback, and an operator whose import falls outside the slice fails publication (`sdk_slice_incomplete`).
- Failure codes: `slot_abi_violation`, `needs_slot`, `sdk_slice_incomplete`, `unsupported_platform`.


#### 2.8 Return transfer and recovery

**Purpose** Bring the executor's run tree back to the owner as a result capsule and make the returned content re-verifiable locally; after a crash or disconnect, continue from the last verifiable digest.

**Preconditions and inputs**

- The run has ended or failed, and `runs/<run_id>/receipt.json` has been written with schema `capsule-run-receipt/1` (`operon/capsule/service.py:1924`).
- Capsule identity is unchanged: `capsule_id = "sbx1_" + plan_sha256`, and after adding the run `plan_sha256` must still equal the value from before submission (CAPSULE-MANIFEST-v1 §9); the prefix `sbx1_` follows the frozen protocol and is not migrated (appendix C.3 B-1).
- Paths inside the archive must pass the `CAPSULE-PATH-v1` grammar; an out-of-bounds or illegal member fails with `capsule_path_rejected` (REMOTE-CAPSULE-v1 §9).
- The compatibility gate passes first: `capsule.accept` checks the major versions of slot_abi / capsule_schema / remote_protocol and `required_assets[]`; an application version difference is only logged as a warning and written into `executed_by` (REMOTE-CAPSULE-v1 §8).
- The owner-side connection is established before the pull (`operon/remote_ops.py:203`).
- The archive limit is 64 MiB; exceeding it reports `archive_too_large` (HTTP 413), and truncating or silently dropping run content is forbidden (CAPSULE-MANIFEST-v1 §9).
- Local import requires the trust level `trust="returned"` (`operon/remote_ops.py:643`, `:659`).

**Actions**

1. The executor exports the archive: the `capsule_archive` method (`operon/remote/plan_service.py:57`) packs the plan tree together with `runs/<run_id>/` (export entry in `operon/capsule/service.py`; appendix C.3 B-5 records `:1916/2220`).
2. The owner pulls explicitly: `operon remote capsule-fetch` (`operon/remote_ops.py:609-659`, including `fetch_capsule(capsule_id, run_id)`).
3. The HTTP entry exposes the same capability: `POST /api/v1/remote/capsules/{capsule_id}/fetch` (`src/web/remote_capsule_api.py:142-149`).
4. `operon remote submit` pulls and imports by default right after submission: `operon/remote_ops.py:404-497`, whose docstring states that the archive lands in `download_dir` and is imported with `trust="returned"` (`:419`).
5. Digests are recomputed on import: `tree_sha256` is recomputed with `receipt.json` excluded, and the digest of each item in `outputs[]` is checked (CAPSULE-MANIFEST-v1 §9).
6. Names are recorded for the audit trail: the executor's name and the job id are written into the import record as an audit clue (CAPSULE-MANIFEST-v1 §9; `operon/remote_ops.py:643`).
7. Receipt placement: the remote receipt record `remote-receipt/1` gives `run_receipt.path`/`tree_sha256`/the number of `outputs` (`operon/remote/plan_service.py:471-482`), and locally the run tree is read from that path.
8. Cross-check: `operon remote receipt <job>` reads the anchor's `head_seq` and compares it with the `receipt_path` recorded in the local ledger (appendix C.3 C-1).
9. Crash recovery: take the longest verifiable prefix per RECEIPT-STATE-v1 §6, decide step by step whether to skip or re-execute, and recompute `tree_sha256` at every checkpoint to compare against the anchor.
10. Retrieval after cancellation: a reclaimed capsule returns as `recovery_required`, lands locally through the same fetch path, and is then recovered locally per §6 (REMOTE-CAPSULE-v1 §6).

**Protocol constraints**

- Required: the executor never calls back to the builder; the builder can only pull (`capsule_archive` followed by `remote capsule-fetch`), and callback, webhook, and reverse SSH are forbidden (CAPSULE-MANIFEST-v1 §9).
- Forbidden: the executor writing `plan/`; the plan digest of the returned archive must equal the identity value recorded before submission, otherwise it fails with `capsule_content_violation` (CAPSULE-MANIFEST-v1 §9).
- Required: one delivery copy per run at `runs/<run_id>/receipt.json`, with fields `run_id`/`status`/`outputs[]`/`records`/`tree_sha256`; the builder must exclude that file and recompute `tree_sha256` (CAPSULE-MANIFEST-v1 §9).
- Required: when the run tree cannot be verified, fail with `capsule_return_invalid`; unverified content must not be stored with `trust="returned"` (CAPSULE-MANIFEST-v1 §9).
- Required: the anchor stays in the executor's run history; `remote receipt` reads the anchor and falls back to the delivery copy only when it cannot be read (CAPSULE-MANIFEST-v1 §9; RECEIPT-STATE-v1 §1).
- Required: the owner verifies the signature of every `receipt_delta` event, keeps only lines with `origin == owner.tree_fp`, and records `to_seq` as the cursor; reading the executor's receipt file is forbidden (REMOTE-CAPSULE-v1 §10).
- On failure: if the pull times out or the peer is unreachable, the job stays in `awaiting_pull` and is retried on the next round, and importing a half archive is forbidden (`operon/remote/runtime.py:509-543`).
- Required: on recovery, an `external` step whose last state is `effect_begin` without `effect_committed` must not be re-run unless the caller explicitly passes `retry_unsafe=true` (RECEIPT-STATE-v1 §6).

**Artifacts and observable results**

- Result capsule: a `.capsule` archive whose `archive_sha256` covers the plan and the run; after import the local side has one more run tree and one more receipt.
- Local ledger: the job moves from `awaiting_pull` to `pulled` and records `receipt_path`, `run_id`, `last_poll_at` (`operon/remote/runtime.py:536-543`).
- Landing location: the archive is written to the `download_dir` given by the caller (`operon/remote_ops.py:609-659`), and `receipt.json` stays inside the run tree.
- Test surface: `tests/test_capsule_return.py` covers return transfer and `trust="returned"` import.
- Archive digests: `archive_sha256` covers the plan and the run and enters the receipt together with `plan_sha256`; if any of them differs from the locally recomputed value, the import is rejected (CAPSULE-MANIFEST-v1 §9).

**Failures, recovery, and current state**

- Receipt pull fails: the job stays `awaiting_pull` and retries with backoff; if no
  connection exists, `ensure_connection` runs first.
- The network drops during the return transfer: the local run tree is unaffected; re-run
  `remote capsule-fetch`; archive segments are re-fetched by digest and a bad segment is never
  stored.
- `archive_sha256` or `plan_sha256` differs from the locally recomputed value: the import is
  refused, the job stays `awaiting_pull`, and the reason is recorded.
- A `trust="returned"` import fails: no run tree is written, the remote receipt still exists,
  and the fetch can be retried.

#### 2.9 Upgrade and deletion

**Purpose** How a new version enters the install root without affecting old trees; how any
tree is deleted; what boundaries apply with zero trees left and at uninstall.

**Preconditions and inputs**

- `trees.json` (schema `operon-trees/1`) is the only authority on tree identity; there is no
  `current` pointer and no `active`/`retired` state.
- `root/` is the fixed root shared across versions and the smallest non-replaceable unit:
  installing or deleting a tree never touches it, and only uninstall clears it (§2.1, §2.10).
- The payload to install carries a digest; the directory name `<version>-<tree_fp>` is for
  display only, and the resolver reads that tree's `installation.json` (Appendix B).
- Before deletion the target tree must be confirmed not running: no server/endpoint, no
  running job, no lease (Appendix B).
- Directories under `versions/` are immutable: staging first, then verify the digest and
  atomically rename (Appendix B).

**Actions**

1. Upgrade = install a new tree: `operon tree install --version <v> --payload <path>`
   (`operon/tree_cli.py:157-161`) lands in `versions/<version>-<tree_fp>/` and writes that
   tree's `installation.json` (`operon/tree_registry.py`).
2. Select a tree: the old tree changes by not a single byte and remains a legal target; the
   next `operon run --tree <new_fp>` chooses the new tree — there is no "change current" step.
3. Downgrade = install an older-version tree and select it explicitly; old and new may both
   be registered and running at once.
4. Delete a tree: `operon tree remove <tree_fp> --confirm <tree_fp>`
   (`operon/tree_cli.py:162-165`); `--confirm` must equal `tree_fp`, otherwise
   `invalid_request`.
5. Pre-deletion check: only whether it is running (endpoint, `run/trees/<tree_fp>.lock`,
   lease); running means `tree_in_use` by default, and `--force` deletes it with a warning
   (`operon/tree_registry.py:201-227`).
6. Deleting the last tree: allowed; afterwards nothing is re-elected and no pointer changes,
   the `trees` map in `trees.json` becomes empty, and the install root is kept.
7. Uninstall: remove the whole install root (all trees + `versions/` + `root/` + `assets/` +
   `pool/` + `run/` + `workspace/` + `trees.json`); this is the only action that removes the
   install root (Appendix B).
8. Uninstall confirmation: the dialog lists item by item the receipts, capsules, libraries,
   environments, and workspaces that will be lost; `--keep-workspace` keeps only
   `<install-root>/workspace/` (Appendix B).
9. Self-check: `operon selfcheck` (`operon/cli.py:228-231`) checks layout, registry, libraries,
   and generations read-only and outputs an `operon.selfcheck/1` report
   (`operon/selfcheck.py:315`); a corrupt install exits with code 2 (`operon/__main__.py:28`).
10. Single-tree verification: `operon tree verify <tree_fp> [--deep]`
    (`operon/tree_cli.py:168-170`) checks records, directories, receipts, and manifests.

**Protocol constraints**

- Required: upgrade = install a new tree and select it explicitly; overwriting existing
  directories under `versions/` in place is forbidden; a failure deletes only the partial
  tree, leaving old trees and receipts untouched (Appendix B).
- Required: a tree record carries no `state`/`current`; a deletion triggers no "re-election",
  because there is no pointer to re-elect (Appendix B).
- Required: deleting any tree (including the last one) is legal, with "not running" as the
  only precondition; zero trees is a legal terminal state and the install root is kept (§3.2
  single source of state, Appendix B).
- Forbidden: installing or deleting a tree touching `root/`, `assets/`, `pool/`,
  `workspace/`, or other trees; `root/` can be cleared only by uninstall (Appendix B).
- On failure: when self-check finds corruption it must explicitly report
  `install_root_corrupt` and refuse to start, and must not continue silently (§2.10
  self-check).
- Forbidden: parsing `tree_fp` out of the directory name — it must come from that tree's
  `installation.json` and the registry record (Appendix B.2).

**Artifacts and observable results**

- `trees.json` gains or loses one record; no pointer file changes with it.
- `versions/<version>-<tree_fp>/installation.json`: `tree_fp`, `version`, `install_uuid`,
  `payload_sha256` (Appendix B).
- Self-check report JSON: schema `operon.selfcheck/1`, with a per-item `status` and a
  `repairable` flag (`operon/selfcheck.py:34-35`, `:315`).
- After uninstall, `Operon-assets/` and `workspace/` remain as sibling directories of the
  install root, and `--purge-data` clears only `<root>/data` (appendix C.3 A-12).

**Failures and recovery**

- A new tree installs badly: only staging and the partial tree are deleted, old trees and
  receipts are untouched, and the next run still targets the old tree.
- Deletion is interrupted: the registry and the directory may each be half-deleted; the
  self-check reports a repairable `install_root_corrupt`, `--repair` rebuilds it, and nothing
  deletes the directory automatically.
- Forced deletion of a running tree: allowed (`--force`); the in-flight run is treated as
  failed and marked interrupted rather than pretending to succeed.
- A tree is running at uninstall: refused; stop the tree first.

**Why it is this way.** With no "current tree", selection happens only in the command line and
in job parameters: one run records exactly one tree, and there is no implicit rule such as
"re-elect after deleting current". Several trees coexisting is therefore the normal case
rather than an exception — acceptance, rollback, and canary all work by installing another
tree, not by switching a pointer.

#### 2.10 Interfaces, self-check and isolation

This section closes three cross-cutting concerns: how one set of capabilities is
exposed through the command line, HTTP, MCP and the UI; who notices a broken
install root; and what keeps trees from interfering with each other.

```text
action catalog (one copy)
├── CLI       operon <verb> <noun>
├── HTTP      POST /api/v1/<verb>/<noun>
├── MCP       operon_<verb>_<noun>
└── Studio    panel -> the same group of actions
```

**Purpose.** Let "what can be done" have exactly one definition, with the four
surfaces as four projections of one action catalog; and let a bad root be
rejected on the first request instead of failing halfway through a run.

**Preconditions and inputs.** A registered action catalog, the tree's install
record, and a writable self-check result file.

**Actions.** An action is registered once in `operon/action_registry.py:606`; the CLI and MCP are generated from it (`operon/action_cli.py:29`); HTTP and the UI forward along the same route table. `operon selfcheck` (`operon/cli.py:228`, `operon/selfcheck.py`) checks install records, pointers, manifests and library consistency, and writes the conclusion to `selfcheck.last.json`, not rewriting the same conclusion within 60 seconds.

**Protocol constraints.** The action set of the four surfaces must have a single
source; a hand-written second list is forbidden. A bad root returns
`install_root_corrupt` on the first request , and there is no "degraded
run". Self-check is read-only; only `--repair` may change anything, and it
writes a backup first.

**Products and visible results.** The action catalog and the generated routes; `selfcheck.last.json` and the UI's last self-check time.

**Failure and recovery.** A failing self-check does not block reads from an
installed tree, but blocks new installs and upgrades; a failed repair keeps its
backup; a corrupted self-check result file counts as no record, and the check is
run once more.

**Why this way.** If each of the four surfaces wrote its own action table, they
would inevitably drift into four semantics; compressing "what can be done" into
one place turns drift into a generated-artifact comparison instead of a semantic
argument.

**Isolation boundary.** One writer per tree (lease); remote execution uses its
own slots and asset library and never borrows the owner's; assets are addressed
by logical name and digest, never by a physical path shared across trees.

### 3. Invariants

The previous nine sections described how the system runs, step by step. This section inverts that: six properties must hold at every step. They are design constraints, not features. Violating any one of them should be treated as a defect, not as "an implementation choice of some module".

One further flow constraint holds on the execution path: a tree never runs a capsule
directly, and every task is dispatched by the pool (§2.6) — a projection of these six onto
the run entry point, not a seventh property.

```mermaid
flowchart TD
  I[Six invariants] --> A[Identity first]
  I --> B[Single source of state]
  I --> C[Explicit failure]
  I --> D[Read-only validation]
  I --> E[Contract boundary]
  I --> F[Offline first]
```

#### 3.1 Identity First

**Requirement.** Trees, capsules, operators, graph nodes, and receipt lines each have an independently computable identity; any judgment that "this is the same thing" must go back to identity, not to a path, a name, or a timestamp.

**Why.** Paths can move, names can collide, and timestamps can be changed; only a digest computed from scratch can produce the same answer on two machines. A tree copied wholesale gets a new `tree_fp`; a renamed capsule yields `capsule_identity_mismatch`; these are results the design intends, not blemishes.

**Where it lands.** Tree registry (§2.1), capsule manifest (§2.4), graph node pin (§2.3), receipt chain (§2.7).

#### 3.2 Single Source of State

**Requirement.** An object's "current state" may have only one authoritative source; everything else is a projection of it. Run state comes from the event log; installation state from the registry; asset state from reconciling the manifest with the disk; connection state is a derived display state.

**Why.** Two copies of state will inevitably drift, and after the drift the only recourse is an ad hoc convention about "which one prevails", a convention that fails as interfaces are added. That the UI, CLI, HTTP, and MCP read the same service and the same log is a direct corollary of this invariant.

**Where it lands.** Shared application service (§2.10, interfaces and self-check), event log (§2.7), registry (§2.1).

#### 3.3 Explicit Failure

**Requirement.** A failure must have an enumerable reason code and must not produce a "half-success" intermediate state. Better not to execute at all than to execute degraded, to guess as best one can, or to retry silently until success.

**Why.** Partial receipt, partial installation, and partial return all turn "what is missing" into something undecidable; once silent degradation is introduced, the result the user sees can no longer be attributed. The protocol's failure codes (`resource_missing`, `capsule_path_rejected`, `manifest_stale`, `slot_abi_violation`) are the concrete form of this invariant.

**Where it lands.** Commit check (§2.3), import validation (§2.4), four asset states (§2.5), handshake (§2.6), receipt chain (§2.7).

#### 3.4 Read-Only First, Repair Explicit

**Requirement.** Self-check is read-only by default: it reports only and changes nothing. Any write-type repair must be explicitly triggered by the user and may rebuild only rebuildable artifacts (registry, documentation, cache); it must not move user data or change identity.

**Why.** An automatic repair changes the state of the system before the problem is understood, making "why it broke" irreproducible; and mixing rebuildable artifacts with user data in a single repair trades evidence for convenience.

**Where it lands.** The `operon doctor` and `--repair` boundary (§2.1), registry rebuild (§2.2), tree identity not rewritten by repair (§2.1).

#### 3.5 Contract Boundary

**Requirement.** The two products interact only through the SDK contract; the application does not import the implementation, and HTTP does not import the implementation; cross-version compatibility is decided only by three items, protocol major, slot ABI, and SDK generation, not by "best-effort adaptation".

**Why.** One implicit import turns an implementation detail into a de facto contract, after which any refactoring becomes a breaking change. Reducing the compatibility criterion to three checkable numbers means "can they work together" can be answered at handshake time instead of being discovered halfway through a run.

**Where it lands.** Ownership boundary (§1.3), three-item handshake check (§2.6), slot ABI (SLOT-ABI-v1).

#### 3.6 Offline First

**Requirement.** Installation, commit, execution, and validation do not depend on the network; the network is used only for distribution (downloading artifacts, pulling remote results). Anything that can be completed offline must not fail because an online service is unavailable.

**Why.** The common form of an analysis machine is an isolated network, an intranet, or no external network; putting validation or dependency resolution on an online service makes the most critical step depend on the least controllable link. Asset manifests, capsule digests, and the registry are all locally re-verifiable artifacts designed for this purpose.

**Where it lands.** Offline asset root (§2.5), self-contained capsule (§2.4), install validation without the network (§2.1), result return by pull only (§2.8).

## Appendix A Protocol Index

Each of the thirteen protocols governs one stretch of the lifecycle. The full articles live in
their own files; the body inlines only the "must / forbidden / failure code" constraints and
never repeats the articles.

Status has three tiers. Five (`ASSET-MANIFEST-v1`, `CAPSULE-MANIFEST-v1`, `RECEIPT-STATE-v1`,
`REMOTE-CAPSULE-v1`, `SLOT-ABI-v1`) were signed frozen by the owner on 2026-12-10 and recorded
in `freeze.json` and `APPROVAL-2.5.json`; `GRAPH-v1` (implemented 2026-12-11),
`PLAN-PUBLISH-v1` and `INSTRUCTION-v1` (frozen 2026-12-11), and `GATEWAY-v1` (implemented
2026-12-11, not frozen) are "additional protocols" in `PROTOCOL-STATUS.md`, outside the signed
set and not changing `freeze.json`;
`PROVISION-v1`, `LIBRARY-WHEEL-v1` and `OPERATOR-CATALOG-v1` remain drafts, while
`OPERATOR-SDK-v4` records the declaration contract at protocol 4.0. The directory holds thirteen
English originals and thirteen Chinese translations, one pair per protocol, and each file
states its own status.

| Protocol | Meaning | One line | Section |
| --- | --- | --- | --- |
| [`PROVISION-v1`](design/protocols/PROVISION-v1.md) | Provisioning | Layout, installation, deletion, uninstall and self-check of an install root. | §2.1 |
| [`OPERATOR-SDK-v4`](design/protocols/OPERATOR-SDK-v4.md) | Operator SDK | The declaration contract for operators and Readers (protocol 4.0). | §2.2 |
| [`LIBRARY-WHEEL-v1`](design/protocols/LIBRARY-WHEEL-v1.md) | Library package | Libraries distributed as wheels: verify, install, uninstall. | §2.2 |
| [`OPERATOR-CATALOG-v1`](design/protocols/OPERATOR-CATALOG-v1.md) | Operator catalog | Read-only index of installed libraries and operators. | §2.2 |
| [`GRAPH-v1`](design/protocols/GRAPH-v1.md) | Graph | Document form, binding triple and canonical digest of a graph. | §2.3 |
| [`CAPSULE-MANIFEST-v1`](design/protocols/CAPSULE-MANIFEST-v1.md) | Capsule manifest | Two trees, five digests and the path grammar of a capsule. | §2.4 |
| [`ASSET-MANIFEST-v1`](design/protocols/ASSET-MANIFEST-v1.md) | Asset plan | Signing, materialization, linking and collection of assets. | §2.5 |
| [`REMOTE-CAPSULE-v1`](design/protocols/REMOTE-CAPSULE-v1.md) | Remote capsule | Control plane, data plane, tokens and the compatibility gate. | §2.6 |
| [`PLAN-PUBLISH-v1`](design/protocols/PLAN-PUBLISH-v1.md) | Plan publication | How a tree publishes plans, version coexistence, TTL and expiry. | §2.6 |
| [`INSTRUCTION-v1`](design/protocols/INSTRUCTION-v1.md) | Instruction | One-shot requests, idempotency keys, tree selection and the one-shot response. | §2.6 |
| [`GATEWAY-v1`](design/protocols/GATEWAY-v1.md) | Gateway | One gateway per root, single instance, stateless, loopback only; handshake, health, method index and retirement. | §2.6 |
| [`RECEIPT-STATE-v1`](design/protocols/RECEIPT-STATE-v1.md) | Receipt state | The state chain, signatures, leases and recovery on the executor. | §2.7 |
| [`SLOT-ABI-v1`](design/protocols/SLOT-ABI-v1.md) | Run slot | Slot namespaces, the import allow-list and step I/O. | §2.7 |

Subsection numbers inside a protocol (such as `RECEIPT-STATE-v1 §6`) belong to that protocol;
cite them with the protocol name.

`PLAN-PUBLISH-v1`, `INSTRUCTION-v1` and `GATEWAY-v1` are new in this revision; the body
cites them by name. All three sit outside the signed set, and `GATEWAY-v1` is not frozen;
`PROTOCOL-STATUS.md` is authoritative for status.

## Appendix B Implementation Details

This appendix is organized by code segment; each segment states only four things: where it is (file and line numbers, per the working tree), what it is responsible for, how it connects to the other segments, and which section of the body it corresponds to. No source is pasted; where needed, only a one-line signature-level reference is given.

### B.1 Install root and records

- **Location.** `operon/installation.py`: `installed_root():42`, `stable_root():71`, `library_root():146`, `workspace_root():299`, `configure_environment():334`.
- **Responsibility.** Derives the install root from where the code sits, parses the record file, and decides which directories the library, the workspace and the managed pool each fall in; when the fixed root and the install root are separate, it performs the mapping.
- **Relations.** Called by `tree_registry.py` and `library_install.py`; it only reads the filesystem and the records, and does not create directories.
- **Corresponds to.** §2.1 Installing one tree.

### B.2 Tree registry and lease

- **Location.** `operon/tree_registry.py`: `TreeRegistry:83`, `compute_tree_fp_v2():62`, `tree_name():74`, `require():176`, `remove():399`, `runtime_uses():254`; `operon/run_lease.py`: `acquire():101`, `TreeLease:39`.
- **Responsibility.** Maintains the tree inventory and tree fingerprint, offers explicit tree selection (`require`) and safe removal; a lease guarantees a single writer per tree.
- **Relations.** Both installation and removal go through the registry; before running, exclusive access is requested from the lease, and the lease is checked before removal.
- **Corresponds to.** §2.1, §2.9.

### B.3 Library install and environment composition

- **Location.** `operon/library_install.py`: `library_preflight():294`, `install_library():1096`, `uninstall_library():1238`, `_compose_environments():536`, `ensure_environments():560`; `operon/library_wheel.py`, `operon/library_bundle.py`.
- **Responsibility.** Validates the `.whl`'s `RECORD`, the library documentation and the dependencies, handles same-name conflicts, composes the runtime environment, commits atomically and writes the library manifest.
- **Relations.** Upstream is the whl generated by `library_wheel.py` or supplied externally; downstream it writes the in-tree library directory and the registry entry; `library_pins.py` verifies the pins in reverse when a graph is submitted.
- **Corresponds to.** §2.2 Libraries and operators.

### B.4 Graph parsing and submission

- **Location.** `operon/workflow_spec.py`: `WorkflowLoader:49`, `WorkflowResourceError:22`; `operon/canvas_api.py`, `operon/canvas_plans.py`; `operon/nodes.py`.
- **Responsibility.** Parses the graph document, validates port types and resource declarations, commits a whole transaction keyed by revision, and writes the plan tree to disk.
- **Relations.** Reads operator signatures from the library registry; the commit result is read by capsule assembly and by the asset plan.
- **Corresponds to.** §2.3 Graphs, §2.5 Assets.

### B.5 Capsule assembly and digests

- **Location.** `operon/capsule/build.py`: `stage_capsule():83`, `capsule_id_for():21`; `operon/capsule/digest.py`: `plan_digest():116`, `run_tree_digest():124`; `operon/capsule/identity.py`: `verify_identity():87`.
- **Responsibility.** Cuts the manifest, the operator slice, the inputs and the assets from the plan tree; computes separately a digest that covers only the plan part and a run digest that covers the whole tree; writes and verifies the identity record.
- **Relations.** The input comes from the graph commit result and the library registry; the output is enqueued by `service.py` and verified remotely by `plan_service.py`.
- **Corresponds to.** §2.4 Capsules.

### B.6 Capsule execution and queue

- **Location.** `operon/capsule/service.py`, `operon/capsule/runner.py`, `operon/capsule/cli.py:47`.
- **Responsibility.** Maintains the queue, freezes the execution environment, calls tools step by step, and collects results and declarative results.
- **Relations.** Takes the capsule directory over from `build.py`; each step calls `tool_runner.py`; at the end events are written through `receipt.py`.
- **Corresponds to.** §2.4, §2.7.

### B.7 Receipt ledger

- **Location.** `operon/capsule/receipt.py`: `append_event():335`, `verify_chain():127`, `owner_merge():234`, `reduce_events():359`, `export_receipt():388`.
- **Responsibility.** Generates events carrying a sequence number, a previous digest and a signature; verifies the chain; merges the execution-side and the owner-side ledgers; folds the events into the current state.
- **Relations.** Written by `runner.py`, read by `plan_service.py`, and merged after fetch by `remote_ops.py`.
- **Corresponds to.** §2.7, §5 Receipt state protocol.

### B.8 Asset plan and the four states

- **Location.** `operon/assets/plan.py`, `operon/assets/store.py`, `operon/assets/manifest.py`, `operon/assets/canonical.py`.
- **Responsibility.** Collects the asset requirements from the graph, generates the plan, determines one of the four states by digest and presence, and writes the canonical manifest.
- **Relations.** The input is the graph and the library declarations; the output is consumed by `materialize.py` and referenced by the capsule manifest.
- **Corresponds to.** §2.5, §8 Asset plan protocol.

### B.9 Materialization: download, copy, link, inject

- **Location.** `operon/assets/download.py`, `operon/assets/interpreter.py`, `operon/assets/materialize.py`, `operon/assets/inject.py`, `operon/assets/lock.py`.
- **Responsibility.** Executes the two modes `copy`/`link`, handles cross-volume moves and path escapes, deduplicates by logical name, and injects into the runtime environment.
- **Relations.** Acts only when the plan state is `missing` or `mismatch`; on completion it writes the state back for the next planning round to recompute.
- **Corresponds to.** §2.5.

### B.10 Managed pool and gateway

- **Location.** `operon/managed_pool.py`: `ensure_pool():131`, `serve():377`, `ManagedPoolClient:189`; `operon/pool_service.py`, `operon/pool_client.py`, `operon/gateway.py`.
- **Responsibility.** Starts service processes on demand under admission, allocates ports, establishes control connections, and reclaims them when idle.
- **Relations.** Above it are the CLI/MCP/UI; below it is tool execution; all calls go through the same admission state.
- **Corresponds to.** §2.1, §3 Invariants (single source of state).

### B.11 Remote RPC server

- **Location.** `operon/remote/plan_service.py`: `METHODS:53`, `_capsule_inventory():497`; `operon/remote/provision.py`: `provision():563`, `locate():204`.
- **Responsibility.** Exposes the plan, capsule and inventory methods; installs and launches the service on the remote side; detaches the service process from the session.
- **Relations.** The client is `remote_ops.py`; deployment artifacts are written to the remote install root; the inventory methods are read-only and produce no receipts.
- **Corresponds to.** §2.6, §7 Remote capsule protocol, §11 Provisioning protocol.

### B.12 Client operations and polling

- **Location.** `operon/remote_ops.py`: `:308` fetch after submit, `:330` inventory, `:926` `capsule-fetch`; `operon/remote/runtime.py`: `RemoteRuntime:308`, `_backoff():67`, `inventory():567`.
- **Responsibility.** Assembles requests, maintains connection state, reconnects automatically with backoff, caches inventories, reconciles, fetches the results of finished runs and imports them into the local run tree.
- **Relations.** The server side is `plan_service.py`; downstream it writes the local ledger and `runs/`; the UI reads the same state through `src/web/remote_capsule_api.py:142`.
- **Corresponds to.** §2.6, §2.8.

### B.13 Interface surfaces and documentation generation

- **Location.** `operon/action_registry.py:606`, `operon/action_cli.py`, `operon/action_mcp.py`, `operon/control_api.py`, `operon/operator_docs.py`, `operon/developer.py`.
- **Responsibility.** Unified registration of actions, permissions and routes; generates the CLI and MCP entry points from the same catalog; generates documentation slices and the static registry.
- **Relations.** All surfaces share the same action catalog; the documentation slices and the operator declarations come from the same source.
- **Corresponds to.** §0.3 Fact baseline, §2.2.

### B.14 Remote panel on the UI side

- **Location.** `src/web/remote_capsule_api.py:142`, the connection and run views under `src/web/`.
- **Responsibility.** Exposes connection state, inventory, run state and the most recent error to the UI; it builds no second copy of the state.
- **Relations.** Reads only the state and ledger of `runtime.py`; operations are forwarded to `remote_ops.py`.
- **Corresponds to.** §2.6, §2.8.

### B.15 Plans, instructions and scheduling

- **Location.** `operon/plan_store.py` (`PlanStore:136`, `publish():225`, `get():160`, `expire():281`), `operon/instruction.py` (`InstructionService:166`, `issue():207`, `handle():245`), `operon/dispatch.py` (`select_local_tree():128`, `resolve_target():160`, `dispatch_capsule():257`), `operon/tree_capability.py` (`capable_trees():116`, `select_executor():129`), `operon/slot_select.py` (`slot_inventory():241`).
- **Responsibility.** Keeps several plan versions per `(tree_fp, scope)` with TTL judgement; validates instruction references, idempotency keys and the 4 KiB bound; selects a tree from the slot inventory.
- **Relations.** Upstream is the model and the two paths of §2.6; downstream is execution and receipts in §2.7; it shares the connection with the transport plane in `operon/remote/*`.
- **Corresponds to.** §2.6; lines are as of the 2026-12-11 working tree.

## Appendix C Code Map

This appendix is for locating things only: each row gives the subsystem, the module that carries it, the entry functions to read into from here, and line numbers (per the working tree). Line numbers serve only the first descent; the module and entry names are the stable identifiers.

### C.1 Install and trees

| Subsystem | Modules | Entry points | Responsibility |
| --- | --- | --- | --- |
| Install root and fixed root | `operon/installation.py` | `installed_root():42`, `stable_root():71`, `workspace_root():299` | Resolves the location of the four roots and the record file, and decides where code, library and managed pool each fall |
| Tree registry | `operon/tree_registry.py` | `TreeRegistry:63`, `compute_tree_fp():50`, `_point_current():635` | Version tree inventory, `tree_fp` computation, atomic `current` pointer, removal and archiving |
| Tree run lease | `operon/run_lease.py` | `acquire():101`, `TreeLease:39` | Single writer per tree: exclusive while running, must stop before removal |
| Platform installation | `operon/install_targets.py`, `operon/installation_maintenance.py` | — | Per-platform install locations and the selfcheck and repair entry points |

### C.2 Operator library

| Subsystem | Modules | Entry points | Responsibility |
| --- | --- | --- | --- |
| whl packaging and validation | `operon/library_wheel.py`, `operon/library_bundle.py` | — | Generates the `.whl`, the `RECORD` and the library documentation; two payloads, full library package and module package |
| Library install | `operon/library_install.py` | `install_library():1096`, `uninstall_library():1238`, `library_preflight():294` | Preflight, digests, conflicts, environment composition, atomic commit |
| Library views and routing | `operon/library_catalog.py`, `operon/library_pins.py`, `operon/library_location.py` | — | Operator catalog, graph pin verification, library location resolution |
| Source library | `operon/source_library.py` | — | Builds an installable payload from the library source inside the repository |

### C.3 Graphs, plans, and workflows

| Subsystem | Modules | Entry points | Responsibility |
| --- | --- | --- | --- |
| Graph format and validation | `operon/workflow_spec.py` | `WorkflowLoader:49`, `WorkflowResourceError:22` | Graph document parsing, port type checking, resource declarations |
| Canvas and plans | `operon/canvas_api.py`, `operon/canvas_plans.py` | — | Revisions, transaction commit, plan tree commit to disk |
| Nodes and parameters | `operon/nodes.py`, `operon/parameter_values.py` | — | Node binding, independent JSON per parameter |
| Documents and evidence | `operon/documents.py`, `operon/document_changes.py` | — | Reading and writing node-adjacent Markdown, and change records |

### C.4 Capsules

| Subsystem | Modules | Entry points | Responsibility |
| --- | --- | --- | --- |
| Assembly | `operon/capsule/build.py` | `stage_capsule():83`, `capsule_id_for():21` | Cuts the manifest, the operator slice, the inputs and the assets from the plan tree |
| Digests | `operon/capsule/digest.py` | `plan_digest():116`, `run_tree_digest():124` | The plan digest covers only the plan part; the run digest covers the whole tree including `runs/` |
| Identity | `operon/capsule/identity.py` | `verify_identity():87`, `write_identity():47` | Binds `capsule_id` to the plan digest, recomputed on import |
| Inputs and assets | `operon/capsule/inputs.py` | `migrate_inputs():35` | Input reference migration, the landing point of link mode |
| Execution | `operon/capsule/service.py`, `operon/capsule/runner.py` | — | Queue, freezing, result collection |
| Receipts | `operon/capsule/receipt.py` | `append_event():335`, `verify_chain():127`, `owner_merge():234` | Event generation, signatures, chain verification, merging of the two ledgers |

### C.5 Assets

| Subsystem | Modules | Entry points | Responsibility |
| --- | --- | --- | --- |
| Plan and the four states | `operon/assets/plan.py`, `operon/assets/store.py` | — | Plan generation, `ready/missing/mismatch/stale` determination |
| Install and materialization | `operon/assets/install.py`, `operon/assets/materialize.py` | — | Fetching from a source, landing on disk, linking or copying |
| Canonical form | `operon/assets/canonical.py`, `operon/assets/manifest.py` | — | Digest canonicalization, manifest read and write |
| Locks and index | `operon/assets/lock.py`, `operon/assets/index.py`, `operon/assets/download.py` | — | Concurrency protection, online source index and download |

### C.6 Execution and resources

| Subsystem | Modules | Entry points | Responsibility |
| --- | --- | --- | --- |
| Tool execution | `operon/tool_runner.py` | — | Operator processes, timeouts, output capture |
| Managed pool | `operon/managed_pool.py`, `operon/pool_service.py`, `operon/pool_client.py` | `ensure_pool():131`, `serve():377` | Control connections, admission, on-demand start and stop |
| Gateway | `operon/gateway.py`, `operon/gateway_serve.py`, `operon/gateway_app.py` | `gateway serve` | Always-present role, on-demand start, single instance, loopback only |
| Isolation | `operon/isolation.py`, `operon/isolated_worker.py` | — | Restricted execution and crash isolation |
| Run history | `operon/run_history.py`, `operon/run_log.py` | — | Run index and logs |

### C.7 Remote

| Subsystem | Modules | Entry points | Responsibility |
| --- | --- | --- | --- |
| Client operations | `operon/remote_ops.py` | `:308` fetch after submit, `:330` inventory, `:926` `capsule-fetch` | The call surface of the remote RPC and local ledger writes |
| Runtime polling | `operon/remote/runtime.py` | `RemoteRuntime:308`, `_backoff():67`, `inventory():567` | Automatic connection, inventory reconciliation, fetching finished runs |
| Server | `operon/remote/plan_service.py` | `METHODS:53`, `_capsule_inventory():497` | The method table for plan, capsule and inventory: read-only and write |
| Managed deployment | `operon/remote/provision.py` | `provision():563`, `locate():204` | Installs and launches the service on the remote side, detached from the session |
| Plans and instructions | `operon/plan_store.py`, `operon/instruction.py`, `operon/dispatch.py` | `PlanStore:136` (`publish():225`, `get():160`, `expire():281`), `InstructionService:166` (`issue():207`, `handle():245`), `dispatch_capsule():257` | Plan versions and TTL, instruction validation and idempotent replay, tree selection and dispatch |
| Tree selection and slots | `operon/tree_capability.py`, `operon/slot_select.py` | `capable_trees():116`, `select_executor():129`, `slot_inventory():241` | Slot inventory, capability matching and executor selection |
| Local surface | `src/web/remote_capsule_api.py` | `:142` | The browser-side interface for connection, polling and result reading |

### C.8 Interface surfaces

| Subsystem | Modules | Entry points | Responsibility |
| --- | --- | --- | --- |
| Action catalog | `operon/action_registry.py` | `:606` | Unified registration of actions, permissions and routes |
| CLI and MCP | `operon/action_cli.py`, `operon/action_mcp.py` | — | Two entry points generated from the same catalog |
| Control plane | `operon/control_api.py`, `operon/canvas_api.py` | — | Local HTTP interface and revisions |
| Documentation generation | `operon/operator_docs.py`, `operon/developer.py` | — | Documentation slices and the static registry |

Suggested reading order for the code: start with the four roots in `operon/installation.py`, then the inventory and `current` in `operon/tree_registry.py`, then descend through the sections of this appendix using the "Entry points" column.

## Appendix D Glossary and Legend

### D.1 Glossary

| Term | One-line definition |
| --- | --- |
| Install root | The top-level directory of one installation; records, version trees, workspace, library and managed pool all derive from it. |
| Version tree | A complete installation under `versions/<name>/`, containing the library, the code and its own records. |
| Workspace | The user-facing directory inside a tree, holding graphs, inputs, outputs and local run records. |
| Tree fingerprint | A digest of the content of key files in a tree, used to decide whether two trees have the same origin. |
| Lease | Exclusive write permission for a tree during a run, acquired and released per run. |
| Library | A release unit of a set of operators, Readers and template routes, distributed as a `.whl`. |
| Operator | A single computation unit (Operator) that declares inputs, outputs, parameters and code. |
| Reader | An operator companion that only reads and returns data and does not write workflow state. |
| Adapter | An executable implementation of one operator (Adapter), bound to a specific runtime and dependencies. |
| Declaration | The static description shipped with an operator, which determines the assets, resources and dependencies it needs. |
| Graph | A workflow description made of nodes and edges, with port types and resource declarations. |
| Plan tree | The plan directory committed to disk by revision after graph submission; the input of a capsule. |
| Capsule | A directory or tar that packages all inputs required for one run, with a manifest and identity attached. |
| Manifest | The capsule's `manifest.json`, containing the file list, the digests and the identity reference. |
| Plan digest | A digest covering only the plan tree part, used to decide "the same plan". |
| Run digest | A digest covering all content of the run tree, used to decide "one complete run". |
| Run tree | The landing directory of one run, `runs/<run_id>/`, containing inputs, outputs and the ledger. |
| Receipt | The chained ledger of run events, used to prove "it ran, it ran this, and this is what it produced". |
| Event | One record in a receipt, carrying a sequence number, a previous digest, a signature and an executor. |
| Asset plan | The list of asset requirements collected from operator declarations, each with a logical name, a source and a digest. |
| Logical name | The stable logical identifier of an asset, decoupled from the physical path, for operators to reference. |
| Materialization | Turning the asset plan into copies, links or environment injection on disk. |
| Managed pool | The set of processes and ports started on demand and reclaimed when idle, carrying heavy operators. |
| Pool gateway | The scheduling role every local root always has: started on demand, retired when idle, single instance; the only external egress and only scheduler, which validates instructions, selects a tree and dispatches, with trees not interconnected (§1.1, §2.6, GATEWAY-v1 §0). |
| Gateway | The root's only loopback HTTP surface: identity handshake, plan/instruction writes, health and drain; it never listens externally, and trees and Studio act only as clients (GATEWAY-v1 §2, §7). |
| Executor | The side that receives and executes the capsule (executor). |
| Owner | The side that owns the graph, the assets and the results, initiates execution and fetches the results (owner). |
| Channel | The connection method between owner and executor; in this report always "one-way, owner-initiated". |
| Polling | The way the owner actively asks the executor for its inventory at a fixed interval. |
| Backoff | The strategy of gradually lengthening the interval after a polling or reconnect failure. |
| Settlement | The process at the end of a run that merges the artifacts, receipts and state back to the owner side. |

### D.2 Legend

- `→` Synchronous call or data flow; the caller waits for the return.
- `⇢` An action triggered asynchronously or by polling; the initiator does not wait for a callback from the peer.
- `⇠` A return transfer or a fetch; data flows from the executor to the owner.
- Solid-line boxes are steps completed within one session; dashed-line boxes are steps that cross sessions or networks, or can be interrupted.
- State diagrams draw only states and transitions, not implementation details; sequence diagrams draw only one success path and one failure branch.
- `§` in the text refers to a section of this report; `A.x`/`B.x`/`C.x`/`D.x` refer to subsections of these appendices.
