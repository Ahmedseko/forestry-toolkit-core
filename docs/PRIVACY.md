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
approval. Changes need their own approval. Read-only mode is on until you switch it off.

You can let some of this happen without a new question: a remembered "Allow…" choice, or for the assistant the
**Agent** mode, and **Trusted project** when the model runs on your computer. They never cover rows, attribute values,
coordinates or pictures. They do cover names of layers and fields, counts and totals, so use them only with a service
that may learn those. For a service elsewhere and for MCP clients a remembered yes to send lasts only until QGIS
closes. The values behind a method (field names, equation, factors) are part of a run result. There is no tool that runs
Python or shell code or opens files outside the folders you allow.

A cloud model receives what you approve, and it stays in the conversation and is sent again with later messages until
you start a new chat. Check the terms of the service before you use it with sensitive data. A model on your own computer
(Ollama, LM Studio) keeps everything local.

## What is stored, and where

All of it stays in your QGIS user profile.

| Data | Where |
| --- | --- |
| API keys (NASA FIRMS, model services) | the encrypted QGIS authentication database, protected by your master password |
| Settings, permissions, MCP client names and the SHA-256 of their tokens | QGIS settings. A token is shown once, when you add the client, and is not stored |
| Audit log of tool calls (time, client, tool, result, names of the arguments, never their values) | `forestry_toolkit/audit.jsonl` in the profile folder; starts a new file at 2 MB |
| What you have allowed: client, tool, kind of action, and a hash and the name of the project | QGIS settings, never the project file |
| Earlier chats with the assistant: the text you saw, which can include values from your layers that an answer quoted | `forestry_toolkit/chats/` in the profile, up to 50 files, not encrypted. Delete them with the clock button, or switch "Keep earlier chats" off in the settings |
| The conversation as sent to the service, with tool results | memory only; gone with a new chat or when QGIS closes |
| History of Processing runs | QGIS itself keeps it, with the parameters of each run |

To remove everything, delete the keys on the settings page, revoke the allowed choices, remove the MCP clients, and
delete the `forestry_toolkit` folder in your profile.
