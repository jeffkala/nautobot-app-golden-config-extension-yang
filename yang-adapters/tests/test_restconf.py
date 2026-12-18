"""Test the RESTCONF adapter against mocked HTTP responses (SR Linux has no RESTCONF server)."""

import base64
import gzip
import io
import json
import unittest
from unittest import mock
from urllib.error import HTTPError

from yang_adapters import normalize, remediation, schema
from yang_adapters.adapters import Adapter, RestconfAdapter
from yang_adapters.types import Change

from tests.test_adapters import FIXTURES
from tests.test_discovery import MODULES_STATE, MODULES_STATE_JSON
from tests.test_normalize import LOG, SYS


class Reply(io.BytesIO):
    """A urlopen response."""

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()


def not_found(request):
    return HTTPError(request.full_url, 404, "Not Found", {}, None)


@mock.patch("yang_adapters.adapters.restconf.urlrequest.urlopen")
class TestRestconfAdapter(unittest.TestCase):
    def setUp(self):
        self.adapter = RestconfAdapter("192.0.2.1", "user", "pass", verify=False)

    def test_is_adapter(self, _urlopen):
        self.assertIsInstance(self.adapter, Adapter)

    def test_discover_reads_the_yang_library(self, urlopen):
        urlopen.return_value = Reply(gzip.decompress((FIXTURES / "netconf" / "yang_library.xml.gz").read_bytes()))
        discovered = self.adapter.discover()
        self.assertEqual(discovered.protocol, "restconf")
        self.assertTrue(discovered.modules)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://192.0.2.1:443/restconf/data/ietf-yang-library:yang-library")
        self.assertEqual(request.get_header("Accept"), "application/yang-data+xml")
        self.assertEqual(request.get_header("Authorization"), "Basic " + base64.b64encode(b"user:pass").decode())

    def serve_modules_state(self, urlopen, sources):
        def reply(request, **_kwargs):
            if request.full_url.endswith("ietf-yang-library:yang-library"):
                raise not_found(request)
            if request.full_url.endswith("ietf-yang-library:modules-state"):
                return Reply(MODULES_STATE)
            if request.full_url in sources:
                return Reply(sources[request.full_url].encode())
            raise not_found(request)

        urlopen.side_effect = reply

    def test_discover_falls_back_to_modules_state(self, urlopen):
        self.serve_modules_state(urlopen, {})
        discovered = self.adapter.discover()
        self.assertEqual((discovered.protocol, discovered.server_info["inventory"]), ("restconf", "modules-state"))
        self.assertEqual(len(discovered.modules), 3)

    def test_discover_reads_a_json_only_server(self, urlopen):
        def reply(request, **_kwargs):
            if request.full_url.endswith("ietf-yang-library:modules-state"):
                return Reply(MODULES_STATE_JSON)
            raise not_found(request)

        urlopen.side_effect = reply
        self.assertEqual(len(self.adapter.discover().modules), 3)
        self.assertEqual(len(self.adapter._locations), 3)

    def test_other_errors_on_the_yang_library_raise(self, urlopen):
        urlopen.side_effect = lambda request, **_kwargs: (_ for _ in ()).throw(
            HTTPError(request.full_url, 401, "Unauthorized", {}, None)
        )
        with self.assertRaises(HTTPError):
            self.adapter.discover()

    def test_fetch_schema_reads_the_advertised_source_urls(self, urlopen):
        base = "https://192.0.2.1:443/models/yang"
        self.serve_modules_state(
            urlopen,
            {f"{base}/sonic-acl.yang": "module sonic-acl {}", f"{base}/sonic-acl-common.yang": "submodule c {}"},
        )
        # A new adapter reads the library first, as discovery opens one adapter per step.
        self.assertEqual(self.adapter.fetch_schema("sonic-acl", "2019-11-15"), "module sonic-acl {}")
        source_request = urlopen.call_args.args[0]
        self.assertEqual(source_request.get_header("Accept"), "application/yang")
        self.assertEqual(source_request.get_header("Authorization"), "Basic " + base64.b64encode(b"user:pass").decode())
        # A submodule is found by name; a module the server has no URL or no file for gives nothing.
        self.assertEqual(self.adapter.fetch_schema("sonic-acl-common", None), "submodule c {}")
        self.assertIsNone(self.adapter.fetch_schema("ietf-inet-types", "2013-07-15"))
        self.assertIsNone(self.adapter.fetch_schema("openconfig-interfaces", "2021-04-06"))
        self.assertIsNone(self.adapter.fetch_schema("sonic-acl", "1999-01-01"))

    def test_fetch_schema_only_reaches_this_device_over_https(self, urlopen):
        self.serve_modules_state(urlopen, {})
        self.adapter.discover()
        for url in ("https://198.51.100.7/models/yang/x.yang", "http://192.0.2.1/models/yang/x.yang", "file:///etc/x"):
            with self.subTest(url=url):
                self.adapter._locations = {("x", ""): url}
                calls = urlopen.call_count
                self.assertIsNone(self.adapter.fetch_schema("x", None))
                self.assertEqual(urlopen.call_count, calls)

    def test_get_config_assembles_one_tree_and_skips_missing_paths(self, urlopen):
        def reply(request, **_kwargs):
            if "/ntp" in request.full_url:
                return Reply(json.dumps({"lab-sys:ntp": {"enabled": True}}).encode())
            raise not_found(request)

        urlopen.side_effect = reply
        response = self.adapter.get_config(["lab-sys:system/ntp", "lab-sys:system/lab-log:logging"])
        self.assertEqual(response.encoding, "json")
        self.assertEqual(json.loads(response.data), [{"lab-sys:system": {"ntp": {"enabled": True}}}])
        self.assertEqual(
            [call.args[0].full_url for call in urlopen.call_args_list],
            [
                "https://192.0.2.1:443/restconf/data/lab-sys:system/ntp?content=config",
                "https://192.0.2.1:443/restconf/data/lab-sys:system/lab-log:logging?content=config",
            ],
        )
        with schema.compile_modules({"lab-sys": SYS, "lab-log": LOG}, {"lab-sys": [], "lab-log": []}) as compiled:
            tree = normalize.response_tree(compiled, response, ["lab-sys:system/ntp"])
        self.assertEqual(tree, {"lab-sys:system": {"ntp": {"enabled": True}}})

    def test_other_http_errors_raise(self, urlopen):
        urlopen.side_effect = lambda request, **_kwargs: (_ for _ in ()).throw(
            HTTPError(request.full_url, 401, "Unauthorized", {}, None)
        )
        with self.assertRaises(HTTPError):
            self.adapter.get_config(["lab-sys:system/ntp"])

    def test_set_config_sends_one_yang_patch(self, urlopen):
        changes = [
            Change("replace", "lab-sys:system/ntp", {"lab-sys:ntp": {"enabled": True}}),
            Change("delete", "lab-sys:system/ntp/server[address=192.0.2.9]"),
        ]
        dry = self.adapter.set_config(changes)
        urlopen.assert_not_called()
        self.assertEqual(
            json.loads(dry.payload),
            {
                "ietf-yang-patch:yang-patch": {
                    "patch-id": "nautobot-remediation",
                    "edit": [
                        {
                            "edit-id": "1",
                            "target": "/lab-sys:system/ntp",
                            "operation": "replace",
                            "value": {"lab-sys:ntp": {"enabled": True}},
                        },
                        {"edit-id": "2", "target": "/lab-sys:system/ntp/server=192.0.2.9", "operation": "remove"},
                    ],
                }
            },
        )
        self.assertEqual(remediation.yang_patch(changes), json.loads(dry.payload))

        urlopen.return_value = Reply(b"")
        result = self.adapter.set_config(changes, dry_run=False)
        self.assertTrue(result.committed)
        request = urlopen.call_args.args[0]
        self.assertEqual((request.get_method(), request.full_url), ("PATCH", "https://192.0.2.1:443/restconf/data"))
        self.assertEqual(request.get_header("Content-type"), "application/yang-patch+json")
        self.assertEqual(json.loads(request.data), json.loads(dry.payload))
