# Studio API：远程运行时（remote runtime）

状态：已实现（单测，2026-12-11）；前端不在本补丁内。契约版本 `remote-runtime/1`。

## 鉴权

两个端点都走既有 Studio 鉴权：`bridge.actor(request, "context")`，与
`/api/studio/*` 其他路由相同（`src/web/studio_api.py:750-767`）。未认证请求
在进入处理器前被既有中间件拒绝；处理器不新开无鉴权路由。应用以
`settings.testing` 启动时运行时线程不启动，端点返回 503。

## GET /api/studio/remote/jobs

读取本地台账（`<profile_dir>/remote-jobs.json`），不呼叫远端，因此断网也
能应答。响应：

```json
{
  "schema": "remote-runtime/1",
  "running": true,
  "interval": 20.0,
  "last_poll_at": "2026-12-11T08:00:20+00:00",
  "generated_at": "2026-12-11T08:00:21+00:00",
  "connections": {
    "peer": {"connected": true, "last_poll_at": "2026-12-11T08:00:20+00:00", "last_error": ""}
  },
  "jobs": [
    {
      "connection": "peer",
      "job_id": "run-20261211T081515Z-d7ecd63d",
      "capsule_id": "sbx1_bb084b79...",
      "run_id": "run-20261211T081515Z-d7ecd63d",
      "submitted_at": "2026-12-11T08:15:15+00:00",
      "last_poll_at": "2026-12-11T08:00:20+00:00",
      "status": "awaiting_pull",
      "last_error": "",
      "receipt_path": ""
    }
  ]
}
```

- `status` ∈ `submitted | running | awaiting_pull | pulled | failed | unreachable`。
- `last_poll_at` 可为空串（尚未轮询）；`receipt_path` 仅 `pulled` 后非空。
- 键 `jobs` 按 `submitted_at` 升序；同一 `job_id` 只出现一次。
- 无 remote 连接时 `connections` 为 `{}`、`jobs` 为 `[]`。

## GET /api/studio/remote/{name}/inventory

实时读取远端只读清单，按连接名缓存 5 秒（`RemoteRuntime.inventory`）。
响应为执行端 `capsule_inventory` 原样结构：

```json
{
  "generated_at": "2026-12-11T08:00:20+00:00",
  "capsules": [
    {
      "capsule_id": "sbx1_bb084b79...",
      "plan_sha256": "bb084b79...",
      "imported_at": "2026-12-11T08:10:00+00:00",
      "runs": [
        {
          "run_id": "run-20261211T081515Z-d7ecd63d",
          "state": "completed",
          "started_at": "2026-12-11T08:15:15+00:00",
          "finished_at": "2026-12-11T08:16:02+00:00",
          "receipt_sha256": "d18229e7..."
        }
      ]
    }
  ]
}
```

- `state` 为 `CapsuleRunState` 值：`prepared | running | completed | failed | cancelled`。
- 无 run 时 `runs` 为 `[]`；不含输入/输出字节、归档或文件路径。
- 未知连接名、连接失败：HTTP 502，体为 `RemoteOpsError.to_dict()`
  （`{"code":"remote_unreachable","message":...}` 等）。
- 运行时不存在的部署（例如测试模式）：HTTP 503。
