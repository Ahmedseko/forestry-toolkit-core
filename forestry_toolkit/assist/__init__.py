"""
Tools that an AI client may use, shared by the MCP server and the built-in assistant.

policy.py decides what is allowed, gateway.py is the only way to call a tool, tools_*.py are the tools.
Nothing here opens a network connection.
"""
