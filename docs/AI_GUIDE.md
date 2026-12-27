# AI assistant and GeoAI

Both are optional. **All analysis works without them**, without an account and without internet.

## Assistant

A chat panel that can use the same tools as the [MCP server](MCP_GUIDE.md), with the same permissions and approvals.
You bring your own key (BYOK) or run a model on your own computer.

**Status:** tested against a fake service that speaks the two message formats; **not yet tried with the real services
or local models.**

| Service | Key | Notes |
| --- | --- | --- |
| Claude (Anthropic) | yes | Default model `claude-opus-5-6`. It needs 30-day data retention in your organization; choose another model under zero data retention. |
| OpenAI | yes | Choose a model with the test button. |
| Gemini (Google) | yes | OpenAI-compatible endpoint. |
| Ollama | no | On your computer. Set `OLLAMA_CONTEXT_LENGTH` to 32000 or more, or the tool descriptions are cut off. |
| LM Studio | no | On your computer. Load a model with tool support and enough context. |
| Other (OpenAI format) | as needed | Only `https`, except for a service on this computer. |

Setup: **Settings > Options > Forestry Toolkit**: choose the service, paste the key, press **Test the connection**,
choose a model and save. The first message to a service outside your computer asks you to confirm its address.

* Everything from your project is shown to you before it is sent, and nothing is sent without your approval.
* What you approve stays in the conversation and is sent again with later messages until you press **Clear**.
* **Stop** cancels the running request and tools.
* The conversation is kept in memory only.
* The service charges you by its own rules. The panel shows the token counts that the service reports.
* Models make mistakes. Check numbers and changes before you rely on them.

## GeoAI: your own ONNX models

Tree detection (**Detect trees on an orthophoto**) and road extraction (**Extract roads from imagery**) can use an
ONNX model that you choose. Without a model both use a transparent image method (excess green). No model ships with
the plugin, see [MODEL_LICENSES.md](MODEL_LICENSES.md) for the input and output shapes and for licences.

Install `onnxruntime` for your QGIS Python (the Settings page shows the command). A GPU is used only if you switch it
on and ONNX Runtime has a matching provider; everything runs on the CPU otherwise.

Check any model on your own area with **Assess detection accuracy** or **Assess road accuracy** before you trust it.
