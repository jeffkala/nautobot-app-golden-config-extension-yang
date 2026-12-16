import json
import unittest

from yang_adapters.adapters.base import RawResponse
from yang_adapters.probe import has_data

NETCONF_EMPTY = '<data xmlns="urn:ietf:params:xml:ns:netconf:base:1.0">     </data>'
NETCONF_SET = (
    '<data xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"><system xmlns="http://openconfig.net/yang/system">'
    "<config><login-banner>Authorized</login-banner></config></system></data>"
)


def gnmi(*updates):
    notification = {"timestamp": 1}
    if updates:
        notification["update"] = [{"path": "system", "val": value} for value in updates]
    return RawResponse("json_ietf", json.dumps({"notification": [notification]}).encode())


class TestHasData(unittest.TestCase):
    def test_replies_seen_from_sr_linux(self):
        cases = (
            ("netconf empty data", RawResponse("xml", NETCONF_EMPTY.encode()), False),
            ("netconf with config", RawResponse("xml", NETCONF_SET.encode()), True),
            ("gnmi without update", gnmi(), False),
            ("gnmi empty value", gnmi({}), False),
            ("gnmi leaf value", gnmi("Authorized"), True),
            ("gnmi container value", gnmi({"buffer": [{"buffer-name": "messages"}]}), True),
            ("gnmi false is data", gnmi(False), True),
        )
        for name, response, expected in cases:
            with self.subTest(name):
                self.assertEqual(has_data(response), expected)
