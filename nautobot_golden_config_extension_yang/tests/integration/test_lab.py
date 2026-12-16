"""SR Linux lab reachability from the Nautobot containers."""

import os
import socket
import unittest

from django.test import SimpleTestCase

LAB_NODES = {"srl1": "172.24.24.11", "srl2": "172.24.24.12"}
LAB_PORTS = {"gNMI": 57400, "NETCONF": 830}


@unittest.skipUnless(os.getenv("GC_EXTENSION_YANG_LAB") == "1", "Set GC_EXTENSION_YANG_LAB=1 to run lab tests.")
class LabReachabilityTest(SimpleTestCase):
    """Nautobot can reach every lab node on the ports the adapters use."""

    def test_every_node_answers_on_gnmi_and_netconf(self):
        for node, host in LAB_NODES.items():
            for protocol, port in LAB_PORTS.items():
                with self.subTest(node=node, protocol=protocol):
                    with socket.create_connection((host, port), timeout=5):
                        pass
