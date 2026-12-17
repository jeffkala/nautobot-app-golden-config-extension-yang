import base64
import hmac
import ssl
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ncclient.transport.errors import SSHError
from yang_adapters.adapters import GnmiAdapter, NetconfAdapter, RestconfAdapter
from yang_adapters.adapters.netconf import known_host_key

ED25519 = "AAAAC3NzaC1lZDI1NTE5AAAAIEd25519KeyForTestsOnly000000000000000000"
RSA = "AAAAB3NzaC1yc2EAAAADAQABAAABAQRsaKeyForTestsOnly"


def _hashed(name, salt=b"0123456789abcdefghij"):
    digest = hmac.new(salt, name.encode(), "sha1").digest()
    return f"|1|{base64.b64encode(salt).decode()}|{base64.b64encode(digest).decode()}"


class TestGnmiVerification(unittest.TestCase):
    @mock.patch("yang_adapters.adapters.gnmi.gNMIclient")
    def test_verifies_against_the_ca_file(self, client_class):
        GnmiAdapter("192.0.2.1", "user", "pass", ca_file="/certs/ca.pem").discover()
        kwargs = client_class.call_args.kwargs
        self.assertEqual(kwargs["path_cert"], "/certs/ca.pem")
        self.assertNotIn("skip_verify", kwargs)

    @mock.patch("yang_adapters.adapters.gnmi.gNMIclient")
    def test_uses_the_system_trust_store_by_default(self, client_class):
        GnmiAdapter("192.0.2.1", "user", "pass").discover()
        self.assertEqual(client_class.call_args.kwargs["path_cert"], ssl.get_default_verify_paths().cafile)

    @mock.patch("yang_adapters.adapters.gnmi.gNMIclient")
    def test_skips_verification_when_turned_off(self, client_class):
        GnmiAdapter("192.0.2.1", "user", "pass", verify=False, ca_file="/certs/ca.pem").discover()
        kwargs = client_class.call_args.kwargs
        self.assertTrue(kwargs["skip_verify"])
        self.assertNotIn("path_cert", kwargs)

    @mock.patch("yang_adapters.adapters.gnmi.ssl.get_default_verify_paths")
    def test_no_ca_bundle_is_an_error(self, verify_paths):
        verify_paths.return_value = mock.Mock(cafile=None)
        with self.assertRaisesRegex(ValueError, "no CA file"):
            GnmiAdapter("192.0.2.1", "user", "pass").discover()


class TestGnmiConnectionErrors(unittest.TestCase):
    @mock.patch("yang_adapters.adapters.gnmi.gNMIclient")
    def test_failed_connection_names_the_trust_checks(self, client_class):
        client_class.return_value.connect.side_effect = TimeoutError()
        with self.assertRaisesRegex(ConnectionError, r"signed by a CA in /certs/ca.pem and names 192.0.2.1"):
            GnmiAdapter("192.0.2.1", "user", "pass", ca_file="/certs/ca.pem").discover()

    @mock.patch("yang_adapters.adapters.gnmi.gNMIclient")
    def test_failed_connection_without_verification(self, client_class):
        client_class.return_value.connect.side_effect = TimeoutError()
        with self.assertRaisesRegex(ConnectionError, r"Check that the port answers\.$"):
            GnmiAdapter("192.0.2.1", "user", "pass", verify=False).discover()


class TestKnownHostKey(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "known_hosts"

    def _write(self, *lines):
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return str(self.path)

    def test_port_entry(self):
        path = self._write("# lab", f"[192.0.2.1]:830 ssh-ed25519 {ED25519}")
        self.assertEqual(known_host_key(path, "192.0.2.1", 830), ED25519)

    def test_bare_host_entry_among_several_names(self):
        path = self._write(f"srl2,192.0.2.1 ssh-ed25519 {ED25519} comment")
        self.assertEqual(known_host_key(path, "192.0.2.1", 830), ED25519)

    def test_hashed_entry(self):
        path = self._write(f"{_hashed('[192.0.2.1]:830')} ssh-ed25519 {ED25519}")
        self.assertEqual(known_host_key(path, "192.0.2.1", 830), ED25519)

    def test_prefers_ed25519_over_rsa(self):
        path = self._write(f"[192.0.2.1]:830 ssh-rsa {RSA}", f"[192.0.2.1]:830 ssh-ed25519 {ED25519}")
        self.assertEqual(known_host_key(path, "192.0.2.1", 830), ED25519)

    def test_falls_back_to_other_key_types(self):
        path = self._write(f"[192.0.2.1]:830 ssh-rsa {RSA}")
        self.assertEqual(known_host_key(path, "192.0.2.1", 830), RSA)

    def test_ignores_other_hosts_and_markers(self):
        path = self._write(
            f"192.0.2.10 ssh-ed25519 {ED25519}",
            f"@revoked 192.0.2.1 ssh-ed25519 {ED25519}",
            f"{_hashed('192.0.2.2')} ssh-ed25519 {ED25519}",
        )
        with self.assertRaisesRegex(SSHError, "no host key for 192.0.2.1"):
            known_host_key(path, "192.0.2.1", 830)


class TestNetconfVerification(unittest.TestCase):
    @mock.patch("yang_adapters.adapters.netconf.manager.connect")
    def test_verifies_host_keys_by_default(self, connect):
        NetconfAdapter("192.0.2.1", "user", "pass").fetch_schema("m", None)
        kwargs = connect.call_args.kwargs
        self.assertTrue(kwargs["hostkey_verify"])
        self.assertNotIn("hostkey_b64", kwargs)

    @mock.patch("yang_adapters.adapters.netconf.manager.connect")
    def test_pins_the_key_from_the_known_hosts_file(self, connect):
        with tempfile.NamedTemporaryFile("w", suffix="known_hosts", delete=False) as known_hosts:
            known_hosts.write(f"[192.0.2.1]:830 ssh-ed25519 {ED25519}\n")
        self.addCleanup(Path(known_hosts.name).unlink)
        NetconfAdapter("192.0.2.1", "user", "pass", known_hosts_file=known_hosts.name).fetch_schema("m", None)
        self.assertEqual(connect.call_args.kwargs["hostkey_b64"], ED25519)

    @mock.patch("yang_adapters.adapters.netconf.manager.connect")
    def test_skips_verification_when_turned_off(self, connect):
        adapter = NetconfAdapter("192.0.2.1", "user", "pass", hostkey_verify=False, known_hosts_file="/missing")
        adapter.fetch_schema("m", None)
        kwargs = connect.call_args.kwargs
        self.assertFalse(kwargs["hostkey_verify"])
        self.assertNotIn("hostkey_b64", kwargs)


class TestRestconfVerification(unittest.TestCase):
    def test_verifies_by_default(self):
        context = RestconfAdapter("192.0.2.1", "user", "pass")._context  # noqa: SLF001
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    @mock.patch("yang_adapters.adapters.restconf.ssl.create_default_context")
    def test_ca_file(self, create_context):
        RestconfAdapter("192.0.2.1", "user", "pass", ca_file="/certs/ca.pem")
        create_context.assert_called_once_with(cafile="/certs/ca.pem")

    def test_skips_verification_when_turned_off(self):
        context = RestconfAdapter("192.0.2.1", "user", "pass", verify=False)._context  # noqa: SLF001
        self.assertEqual(context.verify_mode, ssl.CERT_NONE)
