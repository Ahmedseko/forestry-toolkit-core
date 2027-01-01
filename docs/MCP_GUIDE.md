# MCP server: use QGIS from an AI client

The optional MCP server lets a client such as Claude Code, Claude Desktop, Codex or the MCP Inspector work with the
open QGIS project: look at layers, run the forestry tools, draw features, make reports. It is **off until you start
it**, listens on `127.0.0.1` only and needs a token for every request.

**Status:** automated tests (protocol, authentication, permissions) on QGIS 3.40, 3.44 and 4.4. Claude Code was tried
once as a real client with the code of 0.1.1 (28 December 2026). Version 0.1.2 was tried with the command line of the
MCP Inspector 2.21.0 over HTTP and through the stdio bridge, and with the official TypeScript client for cancelling
(29 December 2026, [testing](TESTING.md)). **Claude Desktop, Codex and the window of the Inspector were not tried.**
Please report what you find.

## Start

1. Open the Forestry Toolkit panel and the **MCP** tab.
2. **Start** the server (port 8790; change it in Settings if that port is busy).
3. **Add client…**, choose the program and press **Create token**. Copy the text shown into the program as described
   there. The token is shown only once; remove the client to withdraw it.

The text differs per program:

| Program | What you get |
| --- | --- |
| Claude Code | a `claude mcp add --transport http …` command |
| Claude Desktop | a JSON block for `claude_desktop_config.json` that starts the small bridge (`mcp/bridge.py`) with the Python of QGIS |
| Codex | a block for `~/.codex/config.toml` |
| Other | a JSON `mcpServers` block for clients that support Streamable HTTP |

The MCP Inspector connects with `npx @modelcontextprotocol/inspector --server-url http://127.0.0.1:8790/mcp --transport http`
and the header `Authorization: Bearer <token>`.

The server speaks the MCP revision 2026-07-28 and, for older clients, 2025-11-25, 2025-06-18 and 2025-03-26.

## What a client may do

A client always sees the list of tools and algorithms. Everything else depends on these permission levels, which you
set in the MCP tab. The assistant uses the same engine but has its own mode, on its own tab
([AI_GUIDE.md](AI_GUIDE.md)); what one client is allowed never counts for another.

Every MCP client counts as **remote**, wherever it runs: a remembered yes to send a result lasts only until QGIS
closes, and nothing can be allowed for all projects. A client is known by its name and token; removed and added again,
it starts with nothing. Runs are also checked for CRS, units and value ranges, and a scientific method that is new or
has changed is confirmed by you, apart from the permission to run ([AI_GUIDE.md](AI_GUIDE.md)).

| Level | Examples | Default |
| --- | --- | --- |
| Names and structure | list layers and fields | allowed, but each result must still be approved before it is sent |
| View | zoom, select, show or hide layers | ask |
| Contents | attribute values, coordinates, statistics, map pictures | ask |
| Create | new layers and files, styles | ask |
| Web | tools that use a web service | ask |
| Change | edit existing features, save the project | ask |
| Delete | delete features | never |

**Read-only is on** when you start using it: it blocks view changes, creation, web use, editing and deleting. Turn
it off in the MCP tab when you want a client to work on the project.

Each request says in plain words who asks, where it goes, what it does and what data is sent; **Technical details**
shows the exact text. Choose how long a yes lasts (**Allow once** is preselected; for this session; always in this
project; always this tool), then press **Allow** or **Deny**. A choice that is not available for a request is greyed
out with the reason (a result that is sent to a client: once or for this session only). Sending rows, coordinates or pictures, web services, editing, saving and deleting are asked every time. A tool that does something and
returns project information asks twice: before it acts and before the result is sent. No answer in 5 minutes counts as
a denial. **Pause** stops new calls, **Stop all work** cancels what is running and forgets the session choices.
**Permission Manager…** lists what you have allowed, to change, take back or reset; removing a client takes back its
choices too.

## Limits and safety

* No tool runs Python or shell code. Processing algorithms come from a reviewed list; expressions are limited to a
  short list of functions.
* Files are read only from the output folder, the project folder and folders you add in Settings. New files go to the
  output folder and never replace an existing file. A client is told the names of these folders, not their full path.
* Edits of your layers stay in the edit session: **you** save or discard them. A layer that the client created itself
  is saved at once.
* At most 120 calls per minute (adjustable).
* Every call is written to `forestry_toolkit/audit.jsonl` in your QGIS profile: time, client, tool, outcome and the
  names of the arguments, never their values.

See also [PRIVACY.md](PRIVACY.md) and [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## Tools

Project and map: `project_info`, `project_layers`, `project_crs`, `project_save`, `map_extent`, `map_zoom`,
`map_pan`, `map_refresh`, `map_render`, `map_screenshot`, `map_export`.

Layers: `list_layers`, `layer_info`, `layer_fields`, `layer_features`, `layer_statistics`, `expression_preview`,
`layer_add`, `layer_visibility`, `layer_style`, `layer_labels`, `layer_select`, `layer_filter`, `selection_clear`.

Processing: `forestry_tools`, `processing_search`, `processing_algorithm_info`, `processing_run`,
`processing_status`, `processing_cancel`, `processing_history`.

Editing: `create_layer`, `add_features`, `update_attributes`, `edit_geometry`, `digitize_features`,
`delete_features`.

Layouts and reports: `list_layouts`, `layout_info`, `layout_export`, `report_generate`.
