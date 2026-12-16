"""Authenticated client for the legacy loopback server in integration tests."""
import http.client
from http.cookies import SimpleCookie


def session_cookie(host, port):
    connection = http.client.HTTPConnection(host, port, timeout=5)
    try:
        connection.request("GET", "/")
        response = connection.getresponse()
        response.read()
        cookie = SimpleCookie()
        cookie.load(response.getheader("Set-Cookie", ""))
        return "tara_session=" + cookie["tara_session"].value
    finally:
        connection.close()
