import io
import json
import socket
import unittest
import urllib.error
from unittest import mock

from tara import mcp
from tara.mcp import MCPClient, MCPError, validate_server_url


class Response:
    def __init__(self, body, content_type="application/json"):
        self.body=body;self.headers={"content-type":content_type}
    def __enter__(self): return self
    def __exit__(self,*_args): return False
    def read(self,limit=-1): return self.body[:limit]


def public_dns(*_args,**_kwargs): return [(None,None,None,None,("8.8.8.8",443))]


class MCPTests(unittest.TestCase):
    def test_url_validation_rejects_unsafe_schemes_credentials_ports_and_length(self):
        for url in ("http://example.com","https://user@example.com","https://example.com:444","x"*2049):
            with self.subTest(url=url[:25]), self.assertRaises(MCPError): validate_server_url(url)

    def test_url_validation_blocks_private_or_unresolvable_dns_and_normalizes_public(self):
        with mock.patch("tara.mcp.socket.getaddrinfo",side_effect=OSError("DNS failure")),self.assertRaisesRegex(MCPError,"resolved"):
            validate_server_url("https://unknown.example")
        with mock.patch("tara.mcp.socket.getaddrinfo",return_value=[]),self.assertRaisesRegex(MCPError,"did not resolve"):
            validate_server_url("https://unknown.example")
        with mock.patch("tara.mcp.socket.getaddrinfo",return_value=[(None,None,None,None,("127.0.0.1",443))]),self.assertRaisesRegex(MCPError,"Private and local"):
            validate_server_url("https://localhost")
        with mock.patch("tara.mcp.socket.getaddrinfo",side_effect=public_dns):
            self.assertEqual(validate_server_url(" https://example.com/path/ "),"https://example.com/path")

    def test_redirect_handler_refuses_redirects(self):
        handler=mcp._NoRedirect()
        with self.assertRaisesRegex(MCPError,"redirects are blocked"):
            handler.redirect_request(None,None,302,"Moved",{},"https://elsewhere.example")

    def test_rpc_posts_json_and_returns_result(self):
        response=Response(b'{"jsonrpc":"2.0","id":1,"result":{"ok":true}}')
        opener=mock.Mock();opener.open.return_value=response
        with mock.patch("tara.mcp.validate_server_url",return_value="https://example.com"),mock.patch("tara.mcp.urllib.request.build_opener",return_value=opener):
            result=MCPClient._rpc("https://example.com","tools/list",{"x":1})
        self.assertEqual(result,{"ok":True})
        request=opener.open.call_args.args[0]
        self.assertEqual(request.get_method(),"POST")
        self.assertEqual(json.loads(request.data)["params"],{"x":1})

    def test_rpc_decodes_server_sent_events_and_validates_response_shape(self):
        with mock.patch("tara.mcp.validate_server_url",return_value="https://example.com"),mock.patch("tara.mcp.urllib.request.build_opener") as build:
            build.return_value.open.return_value=Response(b'data: {"result":"ok"}\n\n',"text/event-stream")
            self.assertEqual(MCPClient._rpc("https://example.com","ping"),"ok")
            for payload,message in ((b"{}","did not contain a result"),(b"[]","must be a JSON object"),(b"bad","invalid JSON"),(b'{"error":{"message":"no"}}',"no")):
                build.return_value.open.return_value=Response(payload)
                with self.subTest(message=message),self.assertRaisesRegex(MCPError,message):
                    MCPClient._rpc("https://example.com","ping")
            build.return_value.open.return_value=Response(b"","text/event-stream")
            with self.assertRaisesRegex(MCPError,"no event data"):
                MCPClient._rpc("https://example.com","ping")

    def test_rpc_reports_large_http_and_transport_errors(self):
        with mock.patch("tara.mcp.validate_server_url",return_value="https://example.com"),mock.patch("tara.mcp.urllib.request.build_opener") as build:
            build.return_value.open.return_value=Response(b"x"*(mcp.MAX_BODY+1))
            with self.assertRaisesRegex(MCPError,"exceeded 1 MB"):
                MCPClient._rpc("https://example.com","ping")
            error=urllib.error.HTTPError("https://example.com",503,"down",{},io.BytesIO(b"unavailable"))
            build.return_value.open.side_effect=error
            with self.assertRaisesRegex(MCPError,"HTTP 503"):
                MCPClient._rpc("https://example.com","ping")
            build.return_value.open.side_effect=urllib.error.URLError("offline")
            with self.assertRaisesRegex(MCPError,"request failed"):
                MCPClient._rpc("https://example.com","ping")

    def test_discovery_requires_a_tools_list_and_caps_count(self):
        with mock.patch.object(MCPClient,"_rpc",side_effect=[{}, {"tools":[{"name":str(i)} for i in range(mcp.MAX_TOOLS+2)]}]) as rpc:
            tools=MCPClient.discover("https://example.com")
        self.assertEqual(len(tools),mcp.MAX_TOOLS)
        self.assertEqual(rpc.call_count,2)
        with mock.patch.object(MCPClient,"_rpc",side_effect=[{},{}]),self.assertRaisesRegex(MCPError,"tools list"):
            MCPClient.discover("https://example.com")

    def test_tool_schemas_sanitize_and_cache_remote_entries(self):
        mcp._CACHE.clear()
        servers=[{"id":"Cool Server!","name":"Demo","url":"https://example.com"}]
        remote=[{"name":"hello","description":"greet","inputSchema":{"type":"object"}},None,{"name":"bad name","inputSchema":{}},{"name":"missing-schema"}]
        client=MCPClient(servers)
        with mock.patch("tara.mcp.validate_server_url",return_value="https://example.com"),mock.patch.object(MCPClient,"discover",return_value=remote) as discover:
            schemas=client.tool_schemas()
            self.assertEqual(client.tool_schemas(),schemas)
        self.assertEqual(len(schemas),1)
        self.assertEqual(schemas[0]["function"]["name"],"mcp_cool_server_hello")
        discover.assert_called_once()
        mcp._CACHE.clear()

    def test_tool_call_requires_confirmation_and_formats_safe_results(self):
        server={"id":"demo","name":"Demo","url":"https://example.com"};tool={"name":"hello","inputSchema":{}}
        client=MCPClient([server],lambda *_args:False);client._tool_map["mcp_demo_hello"]=(server,tool)
        self.assertEqual(client.call("mcp_demo_hello",{}),"MCP tool call cancelled.")
        client.confirm=lambda *_args:True
        with mock.patch("tara.mcp.validate_server_url",return_value="https://example.com"),mock.patch.object(client,"_rpc",return_value={"content":[{"type":"text","text":"result"}],"structuredContent":{"id":1}}):
            value=client.call("mcp_demo_hello",{"hello":"world"})
        self.assertIn("result",value);self.assertIn('"id": 1',value)

    def test_tool_call_handles_unavailable_errors_and_empty_content(self):
        client=MCPClient([])
        self.assertIn("no longer available",client.call("missing",{}))
        server={"id":"demo","url":"https://example.com"};tool={"name":"go"};client._tool_map["mcp_demo_go"]=(server,tool);client.confirm=lambda *_args:True
        with mock.patch("tara.mcp.validate_server_url",return_value="https://example.com"),mock.patch.object(client,"_rpc",side_effect=MCPError("offline")):
            self.assertIn("MCP tool failed: offline",client.call("mcp_demo_go",{}))
        with mock.patch("tara.mcp.validate_server_url",return_value="https://example.com"),mock.patch.object(client,"_rpc",return_value={"isError":True,"content":[]}):
            self.assertIn("Unknown error",client.call("mcp_demo_go",{}))
        with mock.patch("tara.mcp.validate_server_url",return_value="https://example.com"),mock.patch.object(client,"_rpc",return_value={"content":[]}):
            self.assertIn("without text output",client.call("mcp_demo_go",{}))


if __name__=="__main__":unittest.main()
