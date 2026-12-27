# Security

## Reporting a problem

Please report a vulnerability privately with **Security > Report a vulnerability** on
<https://github.com/Ahmedseko/forestry-toolkit-qgis>, not in a public issue. Say which version of the plugin and of
QGIS you use and how to reproduce the problem. There is no bounty; you will be credited if you wish.

## Supported versions

Only the newest release, on QGIS 3.40 LTR and 4.x.

## What the plugin promises

* Nothing is listening or connecting after installation. The MCP server and the assistant are off until you start
  them.
* The MCP server listens on `127.0.0.1` only, needs a token for every request and refuses requests from web pages.
* No tool runs Python or shell code. Processing algorithms an AI client may run are on a reviewed list; files are
  read only from allowed folders and written only as new files in an output folder.
* Changes and data sharing need your approval. Destructive actions are refused unless you allow them.
* API keys are stored in the encrypted QGIS authentication database.

## Limits

An ONNX model and the data files you open are processed by GDAL, ONNX Runtime and QGIS. Open only files you trust.
Other software running under your user account can reach local servers; a token in your client configuration
protects the MCP server only as far as that file is protected. No external security audit has been made.
