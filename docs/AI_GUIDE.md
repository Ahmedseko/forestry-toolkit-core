# AI assistant and GeoAI

Both are optional. **All analysis works without them**, without an account and without internet.

## Assistant

A chat panel that can use the same tools as the [MCP server](MCP_GUIDE.md), through the same permission engine.
You bring your own key (BYOK) or run a model on your own computer.

**Status:** tried with Gemini (free tier, `models/gemini-3.5-flash-lite`) on QGIS 3.44 with synthetic data. Claude,
OpenAI, Ollama and LM Studio have **only been tested against a fake service** that speaks their message formats.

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
* A new layer gets a card with **Zoom to layer**, **Attribute table**, **Show/hide**, **Statistics** (calculated on
  your computer, nothing is sent) and **Export** (the usual QGIS dialog).
* **Copy** and **Ask again** under an answer, **Try again** under an error.
* **New chat** starts over. The clock button opens earlier chats to read, and deletes one or all. An earlier chat
  cannot be continued: only the text you saw is kept, on this computer, up to 50 chats. Switch it off in the settings.

### Mode

| Mode | What runs without asking |
| --- | --- |
| **Read only** (new installations) | Nothing that changes the map, creates, edits or deletes. Results still need your approval. |
| **Ask before execution** | Nothing: every run and every result is asked for. |
| **Trusted project** | View changes, new layers and files, and sending names, counts and totals. Only for a project that has been saved, and only for that one. |
| **Agent mode** | The same, and twice as many steps per question. Ends when QGIS or the project closes, or with "Stop all work". |

In **every** mode these are asked each time: sending rows, attribute values, coordinates or map pictures; web services;
editing existing features and saving the project; deleting (refused unless you set it to "Ask" on the MCP tab). No mode
overwrites a file, and no tool can read your API keys.

A question offers **Allow once**, **Deny** and, under **Allow…**: for this session, always in this project, or always
for this tool. The button with the lock shows everything you have allowed and takes it back, per client, tool and
project. Permissions are kept in your QGIS profile, never in the project file.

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
