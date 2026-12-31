# OperonSI capsule run protocol

The executing root embeds the only operator interpreter. It is fixed, has no
version identifier, and cannot be installed, replaced, selected, or upgraded. All
operators run through this interpreter. It enforces the OperonSI execution
contract across all Python runtimes.

## Admission and ordering

Before a run is accepted, the root verifies the capsule manifest, paths, and all
plan digests. Any invalid capsule is rejected without assembling an environment or
executing an operator.

For a [local-only capsule](capsule.md#local-inputs), run only on the originating root.
Before admission and again at queued dispatch, verify the original
root, account and frozen revision's local bindings. Read the files directly
at those addresses and verify every length and digest. Use only the bytes
just verified. Missing, changed or unsafe bindings or data prevent execution
and checkpoint reuse. This applies equally to recomputation and resume.
Inspection of the plan and prior records requires no input file access.

For an accepted capsule, the first runtime action is:

1. Read every operator's declared environment requirements from the capsule.
   Reject a missing or empty Python runtime declaration, version or asset
   reference, or a runtime absent from the operator's requirements.
   This check applies to fresh runs, recomputations and resumes.
2. Assemble all of those operator environments and place them in a cache belonging
   only to this run. Artifacts required for assembly are obtained and verified
   through the installed asset library. Missing assets must be reported
   without network access or installation. Enforce trusted implementation
   checks even on administrator-approved material.
3. For every operator, verify that its runtime asset provides the declared
   Python version and required standard library modules. Check all dependencies
   and external resources against that operator's declaration. The dependency
   and external resource lists may be empty. Other operators may use different
   Python and dependency versions in the same run. The executing root must use
   only the verified runtime and packages assembled from the declared assets.
   It must never use Python or packages bundled with OperonSI or installed on
   the host, even if the versions match.

No operator may execute until every operator environment has been assembled and
cached successfully. If any environment cannot be assembled, the run fails before
any operator executes, all partially prepared state is removed, and the failure is
recorded. The root does not install, replace, or downgrade anything while a run is
in progress.

## Execution

By default a new run starts at the beginning of the frozen graph with the
capsule's raw inputs. For each step it executes, the root uses the operator source
from the capsule, that operator's cached environment, and the root's one embedded
interpreter. The root enforces the declared number of input and output Forms
at every step. A reader receives the verified raw files it needs. All data
passed from one operator to another must be Forms. The step receives its
declared parameters and returns exactly its declared outputs.

Each run keeps one latest valid checkpoint. After a step succeeds, the root
atomically replaces the checkpoint with the continuous prefix of completed
steps, their chained digests bound to the run and capsule, and the Forms
still needed by unexecuted steps. A branch may still need Forms produced
several steps earlier. Release each Form after its last use unless selected
for audit. Keep the last valid checkpoint on failure or interruption.

To resume, the requester explicitly identifies a failed or interrupted run of
this capsule on the same executing root and account. The root verifies that
run's checkpoint chain, the exact ports needed at the boundary and the values
and digests of those ports. After admission and full environment preparation,
the new run reuses the verified prefix and starts the first unfinished step
from its beginning. A missing or invalid checkpoint cannot authorize reuse,
select another run or silently start over. The new record identifies its source
and distinguishes reused steps from steps executed here. The source record and
its checkpoint remain unchanged. Independent recomputation always starts with
the raw inputs and reuses no step.

Bind each accepted request to the creation identity, a unique run and a
personal receipt under `~/receipts/`. Retrying the identical request returns
that run. Reject conflicting reuse of its request ID. Continue accepted work
after disconnect. Refresh the receipt from the run with the completed and
total steps and the current operator. Reconnect by request or run ID without
resubmission. A received historical record cannot authorize checkpoint reuse.

The root passes outputs along graph connections in dependency order. A failing
step stops subsequent steps. Partial outputs are never reported as success.

## Results and cleanup

Each run has a separate, persistent JSON computation log. It records execution
status, the exact `(library_id, library_version, operator_id)` and implementation
digests of each attempted step, its status, and the digest of every output port
of each completed step. Preserve all non-Form outputs, including computation
summaries, in the JSON log. Neither log entries nor files can supply inputs
to downstream operators.

Only after every step succeeds may the root publish success. The final results
are exactly the writer files, preserved in full with their digests. A run
without a writer can succeed with an empty set of files. Its JSON log remains
available. Remove that run's working checkpoint and intermediate Forms on
success. A failed run records the actual failure and never presents partial
outputs as a result.

Before starting a run, the requester may explicitly choose to retain every
Form produced by every completed step for detailed audit. This choice
is off by default, applies to that run alone, and is bound to the request and
record. Audit data survives completion. A resumed audit requires actual outputs
for the entire reused prefix. If any were discarded, require an explicit new
run from the raw inputs for a complete audit. Digests support comparison but
cannot recover discarded values. Recomputed values belong to the new run.
Never backfill, rewrite or remove a previous run's record or results.
Historical inspection
does not authorize execution of a graph with non-Form connections.

When the run finishes, whether it succeeded or failed, the root deletes the
environment cache assembled for that run. The cache is never retained for a later
run. Verified assets remain available in the asset library. Run outputs and
records are stored separately by run ID and associated with the capsule
in Studio. They are excluded from the environment cache and capsule exchange. The capsule plan and all digests covering it remain unchanged.

Select a successful run and all or some writer files. Verify digests and
copy only those results into a writable personal directory or explicitly
download them to the client. Never overwrite a namesake or remove the
original result. Charge new storage or actual download traffic respectively.
An empty writer set offers only the log and record.
