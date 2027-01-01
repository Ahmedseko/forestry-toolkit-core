# AI assistant and GeoAI

Both are optional. **All analysis works without them**, without an account and without internet.

## Assistant

A chat panel that can use the same tools as the [MCP server](MCP_GUIDE.md), through the same permission engine.
You bring your own key (BYOK) or run a model on your own computer.

**Status:** tried with Gemini (free tier, `models/gemini-3.5-flash-lite`) on QGIS 3.44 with synthetic data. Claude,
OpenAI, other services in OpenAI format, Ollama and LM Studio have **only been tested against a fake service** that
speaks their message formats.

| Service | Key | Notes |
| --- | --- | --- |
| Claude (Anthropic) | yes | Default model `claude-opus-5-6`. It needs 30-day data retention in your organization; choose another model under zero data retention. |
| OpenAI | yes | Choose a model with the test button. |
| Gemini (Google) | yes | OpenAI-compatible endpoint. The free tier has its own rate limits and can answer "high demand". |
| Ollama | no | On your computer. Set `OLLAMA_CONTEXT_LENGTH` to 32000 or more, or the tool descriptions are cut off. |
| LM Studio | no | On your computer. Load a model with tool support and enough context. |
| Other (OpenAI format) | as needed | Only `https`, except for a service on this computer. |

Setup: **Settings > Options > Forestry Toolkit**: choose the service, paste the key, press **Test the connection**,
choose a model and save. The first message to a service outside your computer asks you to confirm its address.
Service and model can then be changed at the top of the Assistant tab.

### The chat

* Your messages are on the right, the answers on the left, written as they arrive. **Stop** cancels the answer and
  the running tools.
* Every tool call is a card: running, completed, failed, denied or cancelled. Open it to see what was sent to the tool
  and what came back. A running tool can be cancelled on its own.
* A new vector layer gets a card with **Zoom to layer**, **Attribute table**, **Show/hide**, **Statistics**
  (calculated on your computer, nothing is sent) and **Export** (the usual QGIS dialog). Rasters and tables get a card
  too; a written file or report gets one with **Open file** and **Open folder**.
* After a forestry calculation the card has **Method and assumptions**: the equation, the values that decide the number
  with their units, and what they assume.
* **Copy** and **Ask again** under an answer, **Try again** under an error.
* **New chat** starts over. The clock button opens earlier chats to read, and deletes one or all. An earlier chat
  cannot be continued: only the text you saw is kept, on this computer, up to 50 chats. Switch it off in the settings.

### Mode

| Mode | What runs without asking |
| --- | --- |
| **Read only** (new installations) | Nothing that changes the map, creates, edits or deletes. Results still need your approval. |
| **Ask before execution** | Nothing: every run and every result is asked for. |
| **Trusted project** | View changes, new layers and files. A model on this computer also gets names, counts and totals; a service elsewhere asks before every such result. Only for a project that has been saved, and only for that one. |
| **Agent mode** | View changes, new layers and files, sending names, counts and totals to any service, and twice as many steps per question. Ends when QGIS or the project closes, or with "Stop all work". |

In **every** mode these are asked each time: sending rows, attribute values, coordinates or map pictures; web services;
editing existing features and saving the project; deleting (refused unless you set it to "Ask" on the MCP tab). Also
asked: a method that is new or has changed (see below).
No mode overwrites a file, and no tool can read your API keys.

### A model on this computer or elsewhere

Only Ollama and LM Studio on this computer, without a cloud model, count as local. Every other service, and every
[MCP client](MCP_GUIDE.md), counts as remote, because it can pass on what it gets.

| What a "yes" can be remembered for | Local | Remote |
| --- | --- | --- |
| Running a tool | this session, this project, this tool (all projects) | this session, this project |
| Sending names, counts and totals | this session, this project | this session |

A remembered choice belongs to one service, address and local/remote; for an MCP client to its name **and token**.

A question lists all the choices (**Allow once** is preselected; for this session; always in this project; always
this tool) and greys out, with the reason, those that it cannot offer; then **Allow** or **Deny**. **Permissions**
(the Permission Manager) lists what you have allowed: change it (also to **Never**), take it back or reset all of it,
per client, tool and project. A choice for this session
is only held in memory; it ends with QGIS, when another project is opened, or with **Stop all work**. The other
choices are kept in your QGIS profile, never in the project file.

### What is checked before a run

For the assistant and MCP clients (not for the Processing toolbox that you use yourself):

* **The method is yours to confirm.** Before the first run of a tool that has a scientific choice (volume, biomass, log
  volume, carbon stock, stand table, sample plot design, slope classes, erosion risk, tree detection from images) you
  see the method, its values and assumptions and are asked, in every mode, also when everything is at its default. A
  later change of method or value is asked again, and so is another input layer when the model chose a value that is not
  the default (equation, form factor, wood density, expansion factor, root ratio, carbon fraction, DBH or height field).
  A run with the same method, values and inputs as the one you confirmed is not asked about again; a new chat, another
  project or **Stop all work** forgets the confirmation.
* **Confirming a method is not a permission.** In the same question you choose how long *running* the tool is allowed;
  that choice never covers a later change of method. When running is allowed already, the question only asks you to
  confirm the method.

* A distance or area in metres is refused on a longitude/latitude layer, and so is slope on degrees. The model is told
  to reproject and which UTM zone holds the data.
* Reprojecting to a zone that does not hold the data is refused, and so is relabelling a layer that already has a CRS.
* A form factor, wood density, expansion factor, root ratio or carbon fraction outside its physical range is refused,
  and so are DBH, height or density fields that look like another unit (millimetres, centimetres, kg/m³).

### What it costs

The panel shows the tokens that the service reports. To keep them low, a service in OpenAI format first gets only the
tools that most questions need (the model can ask for more), long results of earlier questions are shortened, one tool
result is cut at 12,000 characters, and a chat stops at a limit of steps per question (15) and of tokens (300,000),
both adjustable in the settings. Claude gets the same tools for the whole chat, because it refuses a conversation that
was changed afterwards. Measurements: [BENCHMARKS.md](BENCHMARKS.md).

### Before you rely on it

* What you approve stays in the conversation and is sent again with later messages until you start a new chat.
* The service charges you by its own rules.
* Models make mistakes. They may pick another equation or method than you would; check numbers and changes.

## GeoAI: your own ONNX models

Tree detection (**Detect trees on an orthophoto**) and road extraction (**Extract roads from imagery**) can use an
ONNX model that you choose. Without a model both use a transparent image method (excess green). No model ships with
the plugin, see [MODEL_LICENSES.md](MODEL_LICENSES.md) for the input and output shapes and for licences.

Install `onnxruntime` for your QGIS Python (the Settings page shows the command). A GPU is used only if you switch it
on and ONNX Runtime has a matching provider; everything runs on the CPU otherwise.

Check any model on your own area with **Assess detection accuracy** or **Assess road accuracy** before you trust it.
