"""SSH control plane. Dataset payloads and computation stay on the server."""

# Historical requests cannot satisfy admission in docs/protocol/capsule-run.md.
RETIRED_SUBMISSIONS = frozenset({
    "run", "cluster.submit", "cluster.plan.submit", "canvas.prepare", "canvas.execute", "canvas.cancel",
})
