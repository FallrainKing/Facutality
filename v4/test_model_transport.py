import socket
import unittest
from unittest.mock import Mock, patch

import httpx
import model_transport as mt


class Delivery(unittest.TestCase):
    def test_connection_phase_only(self):
        def check(**details):
            return mt.unsent(dict(state="unknown",receipt="",tokens=None,details=mt.json.dumps(details)))
        for kind in ["ConnectError", "ConnectTimeout"]:
            self.assertTrue(check(delivery="before_http", error_type=kind))
        for kind in ["WriteError", "ReadTimeout", "ReadError", "HTTPStatusError", "RemoteProtocolError"]:
            self.assertFalse(check(delivery="before_http", error_type=kind))
        old = dict(error_type="ConnectError", framework="CrewAI", crew_call="call",
                   protocol="responses", error="无法连接模型服务，请检查网络、端口和协议")
        self.assertTrue(check(**old))
        for diff in (dict(error="unknown"),dict(framework="other"),dict(crew_call=""),
                     dict(delivery="unknown"),dict(error_type="ReadTimeout")):
            self.assertFalse(check(**(old | diff)))

    def test_retry_only_unresolved(self):
        dns = httpx.ConnectError("dns")
        dns.__cause__ = socket.gaierror()
        req = Mock(side_effect=[dns, "ok"])
        with patch.object(mt.time, "sleep"):
            self.assertEqual(mt.send(req, lambda: None), "ok")
            self.assertEqual(req.call_count, 2)
        for e in [httpx.ReadTimeout("read"),httpx.ConnectError("fail"),httpx.WriteError("fail")]:
            req = Mock(side_effect=e)
            with self.assertRaises(type(e)):
                mt.send(req, lambda: None)
            self.assertEqual(req.call_count, 1)

    def test_archived_errors(self):
        row = dict(state="unknown",receipt="",tokens=None,
                   details=mt.json.dumps(dict(error=mt.DNS_ERROR,error_type="ConnectError")))
        self.assertTrue(mt.unsent(row))
        for alter in (dict(tokens=0),dict(receipt="has-id"),dict(state="sending"),dict(details='{}')):
            self.assertFalse(mt.unsent(row | alter))
