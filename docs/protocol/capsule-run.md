# Capsule run protocol

The executing root embeds the only operator interpreter. It is fixed, has no
version identifier, and cannot be installed, replaced, selected, or upgraded. All
operators run through this interpreter.

## Admission and ordering

Before a run is accepted, the root verifies the capsule manifest, paths, and all
plan digests. Any invalid capsule is rejected without assembling an environment or
executing an operator.

For an accepted capsule, the first runtime action is:

1. Read every operator's declared environment requirements from the capsule.
2. Assemble all of those operator environments and place them in a cache belonging
   only to this run. Artifacts required for assembly are obtained and verified
   through the installed asset library carrying out the asset plan.

No operator may execute until every operator environment has been assembled and
cached successfully. If any environment cannot be assembled, the run fails before
any operator executes, all partially prepared state is removed, and the failure is
recorded. The root does not install, replace, or downgrade anything while a run is
in progress.

## Execution

After all environments are cached, the root executes the frozen graph starting
from the capsule's raw inputs. For each step it uses the operator source from the
capsule, that operator's cached environment, and the root's one embedded
interpreter. The step receives its declared parameters and connected upstream
outputs and returns only its declared outputs.

The root passes outputs along graph connections in dependency order. A failing
step stops subsequent steps. Partial outputs are never reported as success.

## Results and cleanup

Only when every step succeeds may the root write a successful run record into the
capsule's run directory. The record contains each step's actual output, the final
result, the operator implementation versions actually executed, digests, and the
success status. A failed run records its real failure state instead.

When the run finishes, whether it succeeded or failed, the root deletes the
environment cache assembled for that run. The cache is never retained for a later
run. Run outputs and records are stored in the capsule and are not part of the
environment cache. The capsule plan and all digests covering it remain unchanged.
