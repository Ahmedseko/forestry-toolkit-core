# Architecture

```text
                QGIS desktop                                       outside QGIS
  ┌──────────────────────────────────────┐
  │ Dock: Tools │ Assistant │ MCP        │
  └──────┬───────────┬───────────┬───────┘
         │           │           │
         │       ai/session   mcp/server ◄──── HTTP, 127.0.0.1, token ──── Claude Code, Codex, …
         │           │           │                         mcp/bridge.py ◄─ stdio ─ Claude Desktop
         │           └─► assist/gateway ◄┘   policy, approvals, audit log
         │                     │
         ▼                     ▼
   Processing provider "forestry"  (algorithms/*)  ◄── Toolbox, batch, Model Designer, qgis_process
         │
         ▼
   core/*  (numpy, scipy, GDAL; no QGIS)            net.py ◄─► NASA FIRMS, STAC, model services
```

## Five layers, kept apart

| Layer | Where | Needs network | Needs AI |
| --- | --- | --- | --- |
| Core tools and panel | `core/`, `algorithms/`, `gui/` | no (FIRMS and STAC download data) | no |
| Conventional remote sensing and spatial methods | `core/`, `algorithms/` | no | no |
| Optional GeoAI: your own ONNX model | `core/geoai.py`, used by tree and road tools | no | a model file you choose |
| Optional assistant | `ai/`, `assist/` | yes, unless the model runs locally | yes |
| Optional MCP server | `mcp/`, `assist/` | local only | a client of your choice |

The first two layers work completely without the other three.

## Decisions

* **Every feature is a Processing algorithm** (see [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md)).
* **One policy for every AI caller.** The assistant and MCP clients go through the same gateway, so a permission rule
  holds for both.
* **Threads.** Processing runs algorithms in background tasks. Anything that touches the project or widgets runs on the
  main thread; the gateway marshals calls from server and chat threads there.
* **No compiled parts and no dependencies beyond QGIS**, except optional ones the user installs.
* **Data stays with the user**: no telemetry, no own servers.
