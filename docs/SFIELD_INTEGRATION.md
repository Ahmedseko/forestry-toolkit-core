# Forestry Toolkit and the SField MCP Hub

Design only, written 29 December 2026. Nothing here is implemented, and the SField production backend is not changed.
It was designed from the local MCP server in this repository and the public tool list of the SField connector; the
source of the hub was not available.

## Goals

* One MCP connection for the SField ecosystem and Forestry Toolkit.
* The local MCP server of the plugin keeps working on its own, with no SField account.
* Rasters and other heavy work stay on the user's computer. The hub authenticates, pairs, routes and tracks jobs.

## What works today, without any change

An AI client can connect to both servers at once: the SField hub (remote) and Forestry Toolkit (local, `mcp/bridge.py`
for clients that only start programs). That is two connections, not one, and the local tools are only reachable from a
client on the same computer. This is the recommended setup until the hub can route jobs.

## Target: device jobs

```text
AI client --MCP--> SField hub <--outbound HTTPS only-- connector in QGIS --> Gateway.call() --> Processing
                   (sign-in, pairing,                  (same policy, approval panel and redaction as the local server)
                    routing, job state)
```

The connector is one more caller of `assist.gateway.Gateway.call(name, arguments, client, ...)`. It adds no second
permission system. The computer opens the connection; no port is opened towards the internet.

### Pairing

The device authorization flow (RFC 8628): QGIS shows a short code, the user confirms it while signed in to SField,
and the device receives a token for that device only. Store it with `secrets.py`; either side can revoke it.

### Job

| Field | Rule |
| --- | --- |
| `job_id` | made by the hub; the device runs an id once |
| `tool`, `arguments` | a name and arguments of `mcp.protocol.tool_list()`, checked again on the device |
| `expires` | the device refuses a late job |
| `state` | queued, waiting_approval, running, done, refused, failed, cancelled, expired |
| `progress` | percent and a scrubbed message |
| `result` | only what `Gateway.call` returns, after the user's approval |

The device publishes its own tool list after pairing. The hub shows those tools only while the device is online.

### Rules the device enforces, whatever the hub says

The hub is treated as an untrusted client. Today a local client can be given "allow" for some permissions, and an
approval can be remembered. For jobs from the hub the connector must be stricter, which needs a small change in the
gateway before anything is connected:

* Off by default, and switched on per computer.
* `data` is asked every time; no remembered approvals.
* `edit`, `delete` and `network` are refused.
* Files only inside the folders the user allowed (as today).
* No raster, file path, coordinate or attribute leaves the computer unless the user approved that result.
* Every job is in the history of the panel.

Summaries (area, counts) can still reveal where and what. That is why approval stays on the device.

## What the hub would need (not built)

Device registry and pairing, a job queue with expiry and cancellation, a long-poll or WebSocket endpoint for devices,
routing of MCP `tools/call` to the right device, rate limits and an audit log. Retention of results should be short and
stated to the user.

## Order of work, each step testable alone

1. Stricter rules for a remote caller in the gateway, with negative tests.
2. A connector against a small mock hub in the tests: pairing, one job, refusal, expiry, replay, revocation.
3. A staging deployment of the hub. Production only with the maintainer's approval.

## Open questions for the maintainer

* Which SField identity and token service does the hub use?
* May result summaries be stored on the server, and for how long?
* One device per account, or several?
* `sfield-web` is a fork of GeoLibre: should a GeoLibre plugin (see [MONOREPO.md](MONOREPO.md)) target it too?
