"""MCP over stdio: the transport and the dispatch, and nothing here knows what a film is.

WHY THIS IS HAND-ROLLED, which is the first question anybody should ask. The reference server library
is a pip install away, and taking it would put pydantic, anyio and httpx inside the engine — the one
part of this project that is deliberately Python 3.9-compatible, stdlib-only and free of the ML
dependency tree, because that is what lets it run the way Visionary's engine does and be tested
anywhere. MCP's stdio transport is newline-delimited JSON-RPC 2.0 and the surface a tool server needs
is four methods, so the dependency would buy convenience and cost the one architectural property the
engine has. The repo already speaks a line-marker stdio protocol to the worker for the same reason.

WHAT THAT TRADE COSTS, stated rather than hidden: this file is now responsible for being correct about
a protocol it does not own. So `handle` is PURE — a message dict in, a response dict or None out —
and the whole protocol is unit-testable without a pipe, a socket or a subprocess. The tests assert on
the wire shape the way this repo's other tests assert on argv.

THREE RULES OF THE TRANSPORT that are easy to get wrong and silent when you do:

  1. STDOUT CARRIES JSON-RPC AND NOTHING ELSE. One stray print — a warning, a progress line, a
     traceback — corrupts the stream and the client's next parse fails somewhere unrelated. Every
     diagnostic goes to stderr.
  2. A NOTIFICATION GETS NO RESPONSE. A message with no `id` is a notification; answering one is a
     protocol violation, and `notifications/initialized` arrives on every single session.
  3. A TOOL FAILURE IS NOT A PROTOCOL FAILURE. A tool that raises comes back as content with
     isError, so the model can read what went wrong and try something else. Returning a JSON-RPC
     error instead tells the client the SERVER is broken, and a client is entitled to stop talking to
     it.
"""

import json
import sys
import traceback

# The revisions this server will speak, newest first. Echoing back whatever the client asked for would
# be a lie that only shows up later, as a client using a feature this code has never heard of.
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
LATEST = PROTOCOL_VERSIONS[0]

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


def negotiate(requested):
    """PURE. The protocol revision this session will use.

    The client states what it wants and the server answers with what it will actually speak. An
    unknown version gets our newest rather than an error: the client is then free to disconnect, which
    is the spec's own escape hatch, and a hard failure here would make every future revision of MCP
    break this server on the handshake."""
    return requested if requested in PROTOCOL_VERSIONS else LATEST


def text(s):
    """PURE. A text content block."""
    return {"type": "text", "text": s if isinstance(s, str) else json.dumps(s, indent=1)}


def image(data_b64, mime="image/jpeg"):
    """PURE. An image content block. `data_b64` is base64 ASCII, not raw bytes.

    Images are the whole reason this server exists — a verdict on a nudity moment from a filename and
    a confidence score is a guess, and the client has to be able to LOOK."""
    return {"type": "image", "data": data_b64, "mimeType": mime}


def tool_schema(tools):
    """PURE. The tools/list payload: name, description and input schema, never the callable."""
    return {"tools": [{"name": t["name"], "description": t["description"],
                       "inputSchema": t.get("inputSchema") or {"type": "object", "properties": {}}}
                      for t in tools]}


def _result(mid, payload):
    return {"jsonrpc": "2.0", "id": mid, "result": payload}


def _error(mid, code, message):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def call_tool(tools, name, arguments):
    """The tools/call result for one invocation. Never raises.

    A tool returns a list of content blocks, or a string for the common case. An exception becomes
    isError content carrying the exception's own text, because the model needs to know WHICH failure
    it hit — "no such moment" and "the engine is not running" want different next moves — and a bare
    "tool failed" sends it round the same loop again."""
    by_name = {t["name"]: t for t in tools}
    tool = by_name.get(name)
    if tool is None:
        return {"content": [text("no such tool %r; this server offers %s"
                                 % (name, ", ".join(sorted(by_name))))], "isError": True}
    try:
        out = tool["call"](arguments or {})
    except Exception as e:                      # a tool crash must not take the session down
        traceback.print_exc(file=sys.stderr)
        return {"content": [text("%s: %s" % (type(e).__name__, e))], "isError": True}
    if isinstance(out, str):
        return {"content": [text(out)], "isError": False}
    if isinstance(out, dict):                   # a tool that wants to set isError itself
        return out
    return {"content": list(out), "isError": False}


def handle(message, tools, server_info=None, instructions=""):
    """PURE-ish. One incoming message -> the response dict, or None when none is owed.

    None means "say nothing", and it is returned for every notification. The dispatch is deliberately
    flat and small: `initialize`, `tools/list`, `tools/call`, `ping`. A client asking for prompts or
    resources gets METHOD_NOT_FOUND, which is the honest answer — this server has neither, and
    advertising an empty capability would invite a round trip that can only disappoint."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(None, INVALID_REQUEST, "not a JSON-RPC 2.0 message")
    method = message.get("method")
    mid = message.get("id")
    if mid is None:
        # A notification. `notifications/initialized` is the one that always arrives; anything else
        # unknown is ignored rather than answered, because answering a notification is itself a
        # protocol violation.
        return None
    if not method:
        return _error(mid, INVALID_REQUEST, "no method")
    params = message.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        # JSON-RPC allows positional (array) params and this server takes none. Answered, not
        # raised: `params.get` on a list used to throw out of handle and take serve down with it.
        return _error(mid, INVALID_PARAMS, "params must be an object")

    if method == "initialize":
        return _result(mid, {
            "protocolVersion": negotiate(params.get("protocolVersion")),
            # Tools only. No resources, no prompts, no sampling: every one of those would be a second
            # way to reach the same segment maps, and this server exists to be the only one.
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": server_info or {"name": "discretion", "version": "0"},
            "instructions": instructions,
        })
    if method == "ping":
        return _result(mid, {})
    if method == "tools/list":
        return _result(mid, tool_schema(tools))
    if method == "tools/call":
        name = params.get("name")
        if not name or not isinstance(name, str):
            return _error(mid, INVALID_PARAMS, "tools/call needs a name, as a string")
        return _result(mid, call_tool(tools, name, params.get("arguments")))
    return _error(mid, METHOD_NOT_FOUND, "this server does not implement %r" % method)


def serve(tools, stdin=None, stdout=None, server_info=None, instructions=""):
    """The read-dispatch-write loop. Returns when stdin closes.

    Streams are injected so a test can drive the whole server with two StringIOs and no subprocess.
    A line that is not JSON gets a parse error and the loop CONTINUES: one malformed message must not
    end a session in which decisions are being recorded."""
    fin = stdin or sys.stdin
    fout = stdout or sys.stdout
    while True:
        line = fin.readline()
        if not line:
            return 0
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError as e:
            _write(fout, _error(None, PARSE_ERROR, "could not parse: %s" % e))
            continue
        try:
            response = handle(message, tools, server_info, instructions)
        except Exception as e:
            # ONE MESSAGE MUST NOT END THE SESSION — the promise the parse-error branch above already
            # makes, extended to everything after the parse. Found 2026-10-06: an array `params` or
            # an unhashable tool name raised straight out of here, killing the server mid-session
            # with decisions still being recorded. The traceback is not sent: stdout carries JSON-RPC.
            mid = message.get("id") if isinstance(message, dict) else None
            response = _error(mid, INTERNAL_ERROR, "internal error: %s" % type(e).__name__)
        if response is not None and not _write(fout, response):
            # The client is gone. Stopping is right: there is nobody to answer. Note what this does NOT
            # undo — a tool that already recorded a decision recorded it, because the engine holds that
            # write and this end only failed to report it. That asymmetry is the safe one: a decision
            # Adam can see in the map beats a decision nobody made.
            return 0


def _write(fout, payload):
    """One message, one line, flushed. Returns False when the stream is gone rather than raising.

    A buffered response is a hung client, and an unhandled BrokenPipeError is a traceback on every
    ordinary disconnect — which on a stdio server means every time the client exits, since closing the
    pipe IS how a client says goodbye."""
    try:
        fout.write(json.dumps(payload) + "\n")
        fout.flush()
        return True
    except (BrokenPipeError, OSError, ValueError):
        return False
