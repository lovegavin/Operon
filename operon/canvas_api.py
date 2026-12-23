"""Small permission-checked adapters; clients never supply generated manifests."""
from fastapi import Request
from .documents import capsule_required
from .storage.configuration import PROFILE_OWNER


def mount_canvas(app, application, bridge):
    @app.post('/api/v1/canvas-plans/prepare', include_in_schema=False)
    @app.post('/api/v1/canvas-plans/cancel', include_in_schema=False)
    @app.post('/api/v1/canvas-plans/execute', include_in_schema=False)
    async def retired(request: Request):
        bridge.actor(request, 'run')
        raise capsule_required()

    @app.get('/api/v1/canvas-plans/status')
    async def status(request: Request, request_id: str):
        bridge.actor(request, 'context')
        return application.canvas_plans.status(request_id)

    @app.get('/api/v1/canvas-plans/history')
    async def history(request: Request):
        bridge.actor(request, 'context')
        return application.canvas_plans.history()

    @app.get('/api/v1/canvas-plans/outcome')
    async def outcome(request: Request, request_id: str):
        bridge.actor(request, 'context')
        return await application.storage_dispatch.run(lambda: application.canvas_plans.outcome(request_id),
                                                      principal=PROFILE_OWNER, lifecycle=True)
