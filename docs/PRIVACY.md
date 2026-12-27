# Privacy

The plugin has no telemetry, no account and no automatic updates. Installing and starting it opens no network
connection. Everything listed here happens only when you do it.

## Network

| What | When | What leaves your computer |
| --- | --- | --- |
| NASA FIRMS hotspots | when you run the tool | your FIRMS map key, the area, the satellite source and the dates |
| Satellite image search (STAC) | when you run the tool | the area, the date range and the cloud limit, to the STAC service you entered |
| Assistant | after you choose a service and confirm its address | your messages, the description of the tools, and every project result you approve |
| MCP server | when you start it | nothing by itself; the server only listens on `127.0.0.1`. What your MCP client sends on to its own service is up to that client |

## What the assistant and MCP clients can see

A client first sees only the list of tools and algorithms. Every other result (layer names, attribute values,
coordinates, statistics, map pictures, run results) is shown to you exactly as it would be sent and needs your
approval. Changes need their own approval. Read-only mode is on until you switch it off. There is no tool that runs
Python or shell code or opens files outside the folders you allow.

A cloud model receives what you approve, and it stays in the conversation and is sent again with later messages until
you clear it. Check the terms of the service before you use it with sensitive data. A model on your own computer
(Ollama, LM Studio) keeps everything local.

## What is stored, and where

All of it stays in your QGIS user profile.

| Data | Where |
| --- | --- |
| API keys (NASA FIRMS, model services) | the encrypted QGIS authentication database, protected by your master password |
| Settings, permissions, MCP client names and the SHA-256 of their tokens | QGIS settings. A token is shown once, when you add the client, and is not stored |
| Audit log of tool calls (time, client, tool, result, names of the arguments, never their values) | `forestry_toolkit/audit.jsonl` in the profile folder; starts a new file at 2 MB |
| Conversation with the assistant | memory only; gone when you clear it or close QGIS |
| History of Processing runs | QGIS itself keeps it, with the parameters of each run |

To remove everything, delete the keys on the settings page, remove the MCP clients, and delete the
`forestry_toolkit` folder in your profile.
