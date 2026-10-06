"""The MCP wire, which this repo speaks by hand rather than by dependency.

Every test here is about a rule of the protocol that fails SILENTLY when it is broken: a response to
a notification, a tool crash dressed up as a server fault, a diagnostic written onto the message
stream. The whole point of `handle` being pure is that these can be asserted without a pipe."""

import io
import json
import unittest

import mcp_stdio


def _tools(fail=False):
    def call(args):
        if fail:
            raise RuntimeError("no such moment m99")
        return "got %s" % sorted(args)
    return [{"name": "t", "description": "d", "inputSchema": {"type": "object"}, "call": call}]


class HandshakeTests(unittest.TestCase):
    def test_a_version_we_speak_is_echoed_back(self):
        got = mcp_stdio.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                "params": {"protocolVersion": "2024-11-05"}}, _tools())
        self.assertEqual(got["result"]["protocolVersion"], "2024-11-05")

    def test_a_version_we_do_not_know_gets_ours_rather_than_an_error(self):
        """Echoing an unknown version back would be a lie that only surfaces later, as a client using
        a feature this code has never heard of. Failing the handshake would break this server on
        every future revision of MCP. Answering with what we do speak is the spec's own path."""
        got = mcp_stdio.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                "params": {"protocolVersion": "2099-01-01"}}, _tools())
        self.assertEqual(got["result"]["protocolVersion"], mcp_stdio.LATEST)

    def test_it_advertises_tools_and_nothing_else(self):
        """Resources and prompts would each be a second way to reach the same segment maps, and this
        server exists to be the only one."""
        caps = mcp_stdio.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                                _tools())["result"]["capabilities"]
        self.assertEqual(list(caps), ["tools"])


class NotificationTests(unittest.TestCase):
    def test_a_notification_is_never_answered(self):
        """A message with no id is a notification and answering one is a protocol violation.
        notifications/initialized arrives on every single session, so getting this wrong breaks the
        handshake with every client rather than with an unlucky one."""
        self.assertIsNone(mcp_stdio.handle({"jsonrpc": "2.0",
                                            "method": "notifications/initialized"}, _tools()))
        self.assertIsNone(mcp_stdio.handle({"jsonrpc": "2.0", "method": "notifications/cancelled",
                                            "params": {"requestId": 1}}, _tools()))

    def test_a_request_we_do_not_implement_is_an_error_not_silence(self):
        got = mcp_stdio.handle({"jsonrpc": "2.0", "id": 4, "method": "resources/list"}, _tools())
        self.assertEqual(got["error"]["code"], mcp_stdio.METHOD_NOT_FOUND)

    def test_a_message_that_is_not_jsonrpc_2_is_refused(self):
        got = mcp_stdio.handle({"id": 1, "method": "ping"}, _tools())
        self.assertEqual(got["error"]["code"], mcp_stdio.INVALID_REQUEST)


class ToolCallTests(unittest.TestCase):
    def test_the_schema_goes_out_without_the_callable(self):
        """A callable in the payload is not JSON-serialisable, so this would fail as a crash at the
        first tools/list rather than as a wrong answer — but only once something actually connected."""
        payload = mcp_stdio.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                                   _tools())["result"]
        json.dumps(payload)
        self.assertEqual(list(payload["tools"][0]), ["name", "description", "inputSchema"])

    def test_a_tool_that_raises_is_content_with_isError_not_a_protocol_error(self):
        """A JSON-RPC error tells the client the SERVER is broken, and a client is entitled to stop
        talking to it. The model needs to read WHICH failure it hit — "no such moment" and "the engine
        is not running" want different next moves."""
        got = mcp_stdio.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                "params": {"name": "t"}}, _tools(fail=True))
        self.assertNotIn("error", got)
        self.assertTrue(got["result"]["isError"])
        self.assertIn("no such moment m99", got["result"]["content"][0]["text"])

    def test_an_unknown_tool_names_the_ones_that_exist(self):
        got = mcp_stdio.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                "params": {"name": "nope"}}, _tools())["result"]
        self.assertTrue(got["isError"])
        self.assertIn("t", got["content"][0]["text"])

    def test_a_string_return_becomes_one_text_block(self):
        got = mcp_stdio.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                "params": {"name": "t", "arguments": {"a": 1}}}, _tools())["result"]
        self.assertEqual(got["content"], [{"type": "text", "text": "got ['a']"}])


class ServeLoopTests(unittest.TestCase):
    def test_a_malformed_line_does_not_end_a_session(self):
        """One bad message must not end a session in which decisions are being recorded."""
        fin = io.StringIO("{not json\n"
                          + json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/list"}) + "\n")
        fout = io.StringIO()
        mcp_stdio.serve(_tools(), stdin=fin, stdout=fout)
        lines = [json.loads(x) for x in fout.getvalue().splitlines()]
        self.assertEqual(lines[0]["error"]["code"], mcp_stdio.PARSE_ERROR)
        self.assertEqual(lines[1]["id"], 9)

    def test_one_message_per_line_and_nothing_else_on_the_stream(self):
        """Anything but JSON-RPC on stdout corrupts the stream, and the client's next parse fails
        somewhere unrelated to the line that caused it."""
        fin = io.StringIO(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
                          + "\n\n"
                          + json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n")
        fout = io.StringIO()
        mcp_stdio.serve(_tools(), stdin=fin, stdout=fout)
        self.assertEqual(len(fout.getvalue().strip().splitlines()), 1)
        self.assertEqual(json.loads(fout.getvalue())["result"], {})


if __name__ == "__main__":
    unittest.main()


class DisconnectTests(unittest.TestCase):
    """Closing the pipe IS how a stdio client says goodbye, so it must not be an exception."""

    def test_a_client_that_went_away_ends_the_session_without_a_traceback(self):
        """An unhandled BrokenPipeError here is a traceback every single time a client exits normally,
        printed onto the stream the protocol is carried on."""
        class Broken(io.StringIO):
            def write(self, s):
                raise BrokenPipeError("client went away")

        fin = io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n")
        self.assertEqual(mcp_stdio.serve(_tools(), stdin=fin, stdout=Broken()), 0)

    def test_a_failed_write_stops_the_loop_rather_than_working_a_queue_nobody_reads(self):
        """Two messages, the first write fails: the second must not be processed. A tool call answers
        to somebody, and there is nobody."""
        seen = []

        class Broken(io.StringIO):
            def write(self, s):
                seen.append(s)
                raise BrokenPipeError("gone")

        fin = io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n"
                          + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}) + "\n")
        mcp_stdio.serve(_tools(), stdin=fin, stdout=Broken())
        self.assertEqual(len(seen), 1)


class MalformedRequestTests(unittest.TestCase):
    """One message must not end a session in which decisions are being recorded. Found 2026-10-06:
    array `params` and an unhashable tool name raised straight out of handle and killed serve."""

    def test_array_params_are_answered_not_raised(self):
        r = mcp_stdio.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": [1, 2]},
                             _tools())
        self.assertEqual(r["error"]["code"], mcp_stdio.INVALID_PARAMS)

    def test_an_unhashable_tool_name_is_answered_not_raised(self):
        r = mcp_stdio.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                              "params": {"name": ["x"]}}, _tools())
        self.assertEqual(r["error"]["code"], mcp_stdio.INVALID_PARAMS)

    def test_the_session_survives_a_message_that_raises_anywhere(self):
        real = mcp_stdio.handle

        def explode_on_first(message, *a, **k):
            if message.get("id") == 1:
                raise RuntimeError("boom")
            return real(message, *a, **k)

        fin = io.StringIO('{"jsonrpc": "2.0", "id": 1, "method": "ping"}\n'
                          '{"jsonrpc": "2.0", "id": 2, "method": "ping"}\n')
        fout = io.StringIO()
        mcp_stdio.handle = explode_on_first
        try:
            mcp_stdio.serve(_tools(), stdin=fin, stdout=fout)
        finally:
            mcp_stdio.handle = real
        replies = [json.loads(l) for l in fout.getvalue().splitlines() if l.strip()]
        self.assertEqual(replies[0]["error"]["code"], mcp_stdio.INTERNAL_ERROR)
        self.assertNotIn("boom", replies[0]["error"]["message"])
        self.assertEqual(replies[1], {"jsonrpc": "2.0", "id": 2, "result": {}})
