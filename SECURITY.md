# Security

## Reporting a problem

Please report a vulnerability privately with **Security > Report a vulnerability** on
<https://github.com/Ahmedseko/forestry-toolkit-core>, not in a public issue. If you cannot use it, write to
<ahmedseko@sfield.app> instead. Say which version of the plugin and of QGIS you use and how to reproduce the problem.
There is no bounty; you will be credited if you wish.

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

## RustGIS and GeoLibre plugins

Both run with the rights of their app; neither is sandboxed. The RustGIS plugin is a Python process that reads the
chosen GeoTIFF or point layer, opens no network connection and writes no file; its libraries are pinned in
`hosts/rustgis/requirements.txt`. The GeoLibre plugin is one JavaScript file that imports nothing and makes no request.

## Limits

An ONNX model and the data files you open are processed by GDAL, ONNX Runtime and QGIS. Open only files you trust.
Other software running under your user account can reach local servers; a token in your client configuration
protects the MCP server only as far as that file is protected. No external security audit has been made.
