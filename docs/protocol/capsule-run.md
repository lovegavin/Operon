# Capsule run protocol

The executing root embeds the only operator interpreter. It is fixed, has no
version identifier, and cannot be installed, replaced, selected, or upgraded. All
operators run through this interpreter. It enforces the Operon execution
contract across all Python runtimes.

## Admission and ordering

Before a run is accepted, the root verifies the capsule manifest, paths, and all
plan digests. Any invalid capsule is rejected without assembling an environment or
executing an operator.

For an accepted capsule, the first runtime action is:

1. Read every operator's declared environment requirements from the capsule.
2. Assemble all of those operator environments and place them in a cache belonging
   only to this run. Artifacts required for assembly are obtained and verified
   through the installed asset library carrying out the asset plan.
3. For each operator that declares a Python version, use its verified runtime
   asset and check that it provides the required version. Check dependencies
   against that operator's environment. Other operators may use different
   Python and dependency versions in the same run. The root must never
   substitute its own Python for a missing or incompatible declared runtime.

No operator may execute until every operator environment has been assembled and
cached successfully. If any environment cannot be assembled, the run fails before
any operator executes, all partially prepared state is removed, and the failure is
recorded. The root does not install, replace, or downgrade anything while a run is
in progress.

## Execution

By default a new run starts at the beginning of the frozen graph with the
capsule's raw inputs. For each step it executes, the root uses the operator source
from the capsule, that operator's cached environment, and the root's one embedded
interpreter. The step receives its declared parameters and connected upstream
outputs and returns only its declared outputs.

The executing root checkpoints completed steps in order, chaining their digests
to the run and frozen capsule. On explicit request a new run may resume a failed
or interrupted run of that capsule on the same root for the same account. After
the same admission and full environment preparation, it reuses only a continuous
prefix of successful steps whose chain and actual outputs have been verified.
The first unfinished step starts from its beginning. A missing or invalid
checkpoint cannot authorize reuse or silently switch the request to a full run.
The new record identifies the prior run and distinguishes reused steps from
steps executed in this run. The prior record remains unchanged.

The initiating root polls the executing root for the same run and refreshes
its local receipt with the number of completed and total steps and the current
operator when one is running. The progress bar reflects completed steps.
Reconnecting or checking progress does not resubmit the computation.

The root passes outputs along graph connections in dependency order. A failing
step stops subsequent steps. Partial outputs are never reported as success.

## Results and cleanup

Only when every step has succeeded may the root write a successful record into the
capsule's run directory. The record contains each step's actual output, the final
result, the exact `(library_id, library_version, operator_id)` used for each step,
digests, and the success status. A failed run records its real failure state instead.

When the run finishes, whether it succeeded or failed, the root deletes the
environment cache assembled for that run. The cache is never retained for a later
run. Verified assets remain available in the asset library. Run outputs and
records are stored in the capsule and are not part of the
environment cache. The capsule plan and all digests covering it remain unchanged.
