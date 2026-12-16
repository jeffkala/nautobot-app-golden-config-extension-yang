import copy
import unittest

from yang_adapters.mapping import TreeChange, diff

BASE = {
    "_annotate": [{"note": "ignored"}],
    "srl_nokia-system:system": {
        "srl_nokia-ssh:ssh-server": [
            {"name": "mgmt", "admin-state": "enable", "timeout": 0},
            {"name": "mgmt-netconf", "admin-state": "enable", "port": 830},
        ],
        "srl_nokia-logging:logging": {"buffer": [{"buffer-name": "messages", "rotate": 3}]},
    },
}


def _copy(tree):
    return copy.deepcopy(tree)


class TestDiff(unittest.TestCase):
    def test_identical_trees(self):
        self.assertEqual(diff(BASE, _copy(BASE)), [])

    def test_changed_leaf_in_keyed_list_entry(self):
        after = _copy(BASE)
        after["srl_nokia-system:system"]["srl_nokia-ssh:ssh-server"][0]["timeout"] = 600
        self.assertEqual(
            diff(BASE, after),
            [TreeChange("srl_nokia-system:system/srl_nokia-ssh:ssh-server[name=mgmt]/timeout", "changed", 0, 600)],
        )

    def test_added_container_is_reported_once_at_its_root(self):
        after = _copy(BASE)
        ntp = {"admin-state": "enable", "server": [{"address": "192.0.2.1"}]}
        after["srl_nokia-system:system"]["srl_nokia-ntp:ntp"] = ntp
        self.assertEqual(
            diff(BASE, after), [TreeChange("srl_nokia-system:system/srl_nokia-ntp:ntp", "added", after=ntp)]
        )

    def test_list_entries_added_and_removed(self):
        after = _copy(BASE)
        servers = after["srl_nokia-system:system"]["srl_nokia-ssh:ssh-server"]
        removed = servers.pop(1)
        servers.append({"name": "lab", "admin-state": "disable"})
        self.assertEqual(
            [(change.path, change.kind) for change in diff(BASE, after)],
            [
                ("srl_nokia-system:system/srl_nokia-ssh:ssh-server[name=lab]", "added"),
                ("srl_nokia-system:system/srl_nokia-ssh:ssh-server[name=mgmt-netconf]", "removed"),
            ],
        )
        self.assertEqual(diff(BASE, after)[1].before, removed)

    def test_leaf_list_and_annotations(self):
        before = {"m:c": {"methods": ["local"]}, "_annotate": 1}
        after = {"m:c": {"methods": ["tacacs", "local"]}, "_annotate": 2}
        self.assertEqual(diff(before, after), [TreeChange("m:c/methods", "changed", ["local"], ["tacacs", "local"])])

    def test_multi_leaf_key_when_first_leaf_repeats(self):
        before = {
            "m:routes": {
                "route": [{"prefix": "10.0.0.0/8", "vrf": "a", "nh": 1}, {"prefix": "10.0.0.0/8", "vrf": "b", "nh": 1}]
            }
        }
        after = _copy(before)
        after["m:routes"]["route"][1]["nh"] = 2
        self.assertEqual(diff(before, after)[0].path, "m:routes/route[prefix=10.0.0.0/8][vrf=b]/nh")

    def test_qualified_key_name_is_unqualified_in_path(self):
        before = {"m:c": {"entry": [{"m2:id": 1, "v": "a"}]}}
        after = {"m:c": {"entry": [{"m2:id": 1, "v": "b"}]}}
        self.assertEqual(diff(before, after)[0].path, "m:c/entry[id=1]/v")
