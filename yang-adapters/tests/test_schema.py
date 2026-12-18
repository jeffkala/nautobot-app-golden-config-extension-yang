import unittest

from yang_adapters import schema

BASE = """
module lab-sys {
  yang-version 1.1;
  namespace "urn:lab:sys";
  prefix sys;
  import lab-types { prefix t; }
  feature tacacs;
  container system {
    leaf hostname {
      type t:name;
      description
        "The name of the
         system.";
    }
    container aaa {
      if-feature tacacs;
      leaf enabled { type boolean; }
    }
    list server {
      key "address";
      leaf address { type string; }
      leaf port { type uint16; }
    }
    choice mode {
      case simple { leaf simple-mode { type empty; } }
    }
    leaf uptime { type uint32; config false; }
  }
}
"""
TYPES = """
module lab-types {
  namespace "urn:lab:types";
  prefix t;
  typedef name { type string { length "1..63"; } }
}
"""
AUG = """
module lab-ntp {
  namespace "urn:lab:ntp";
  prefix ntp;
  import lab-sys { prefix sys; }
  augment "/sys:system" {
    container ntp { leaf enabled { type boolean; } }
  }
}
"""
DEV = """
module lab-dev {
  namespace "urn:lab:dev";
  prefix dev;
  import lab-sys { prefix sys; }
  deviation "/sys:system/sys:server/sys:port" { deviate replace { type uint8; } }
}
"""
SOURCES = {"lab-sys": BASE, "lab-types": TYPES, "lab-ntp": AUG, "lab-dev": DEV}


class TestDependencies(unittest.TestCase):
    def test_imports_and_includes(self):
        source = "module m { import a { prefix a; }\n  include b;\n  // import c { prefix c; }\n }"
        self.assertEqual(schema.dependencies(source), {"a", "b"})

    def test_closure_reports_missing(self):
        sources, missing = schema.closure(["lab-ntp"], {"lab-ntp": AUG, "lab-sys": BASE}.get)
        self.assertEqual(set(sources), {"lab-ntp", "lab-sys"})
        self.assertEqual(missing, {"lab-types"})


class TestCompile(unittest.TestCase):
    def test_index_paths_kinds_and_types(self):
        with schema.compile_modules(SOURCES, {"lab-sys": ["tacacs"], "lab-ntp": []}) as compiled:
            self.assertTrue(compiled.ok)
            index = compiled.index()
        hostname = index["lab-sys:system/hostname"]
        self.assertEqual(
            (hostname.path, hostname.kind, hostname.config, hostname.type, hostname.module),
            ("lab-sys:system/hostname", "leaf", True, "name (string)", "lab-sys"),
        )
        self.assertEqual(hostname.description, "The name of the system.")
        # A node another module augments in is defined by that module.
        self.assertEqual(index["lab-sys:system/lab-ntp:ntp/enabled"].module, "lab-ntp")
        self.assertEqual(index["lab-sys:system/server"].kind, "list")
        self.assertIn("lab-sys:system/aaa/enabled", index)
        self.assertIn("lab-sys:system/simple-mode", index)
        self.assertFalse(index["lab-sys:system/uptime"].config)
        self.assertEqual(index["lab-sys:system/lab-ntp:ntp/enabled"].kind, "leaf")

    def test_disabled_feature_hides_nodes(self):
        with schema.compile_modules(SOURCES, {"lab-sys": []}) as compiled:
            self.assertNotIn("lab-sys:system/aaa", compiled.index())

    def test_missing_import_is_reported_by_name(self):
        with schema.compile_modules({"lab-sys": BASE}, {"lab-sys": []}) as compiled:
            self.assertFalse(compiled.ok)
            self.assertEqual(compiled.missing, ("lab-types",))

    def test_paths_under(self):
        with schema.compile_modules(SOURCES, {"lab-sys": [], "lab-ntp": []}) as compiled:
            self.assertEqual(
                set(compiled.paths_under(["lab-sys:system/lab-ntp:ntp"])),
                {"lab-sys:system/lab-ntp:ntp", "lab-sys:system/lab-ntp:ntp/enabled"},
            )


class TestCompareAndValidate(unittest.TestCase):
    def test_deviation_shows_as_type_change(self):
        with (
            schema.compile_modules(SOURCES, {"lab-sys": []}) as old,
            schema.compile_modules(SOURCES, {"lab-sys": [], "lab-dev": [], "lab-ntp": []}) as new,
        ):
            changes = schema.compare(old.index(), new.index())
        by_path = {change.path: change for change in changes}
        self.assertEqual(
            by_path["lab-sys:system/server/port"],
            schema.SchemaChange("lab-sys:system/server/port", "type-changed", "uint16", "uint8"),
        )
        self.assertEqual(by_path["lab-sys:system/lab-ntp:ntp"].change, "added")

    def test_validate_intended_data(self):
        with schema.compile_modules(SOURCES, {"lab-sys": [], "lab-dev": []}) as compiled:
            self.assertEqual(
                compiled.validate({"lab-sys:system": {"server": [{"address": "192.0.2.1", "port": 123}]}}), []
            )
            for bad in (
                {"lab-sys:system": {"server": [{"address": "192.0.2.1", "port": 1123}]}},
                {"lab-sys:system": {"no-such-leaf": 1}},
                {"lab-sys:system": {"uptime": 5}},
            ):
                with self.subTest(data=bad):
                    self.assertTrue(compiled.validate(bad))

    def test_prefixed_default_in_deviation_is_rewritten(self):
        types = 'module lab-ids { namespace "urn:lab:ids"; prefix ids; identity LOG; identity LOG_NONE { base LOG; } }'
        target = """
module lab-acl {
  namespace "urn:lab:acl"; prefix acl;
  import lab-ids { prefix ids; }
  container acl { leaf log-action { type identityref { base ids:LOG; } default ids:LOG_NONE; } }
}
"""
        deviation = """
module lab-acl-dev {
  namespace "urn:lab:acl-dev"; prefix dev;
  import lab-acl { prefix acl; }
  import lab-ids { prefix ids; }
  deviation "/acl:acl/acl:log-action" { deviate delete { default "ids:LOG_NONE"; } }
}
"""
        sources = {"lab-ids": types, "lab-acl": target, "lab-acl-dev": deviation}
        with schema.compile_modules(sources, dict.fromkeys(sources, ())) as compiled:
            self.assertIn("lab-acl-dev", compiled.implemented)
            self.assertEqual(compiled.errors, ())
            self.assertEqual(len(compiled.warnings), len(compiled.warnings[:1]))

    def test_unknown_escape_in_a_submodule_keeps_its_backslash(self):
        # As Arista EOS's openconfig-bgp-neighbor: libyang rejects `\u` on a continuation line of a multi-line string.
        main = 'module lab-bgp { namespace "urn:lab:bgp"; prefix bgp; include lab-bgp-neighbor; }'
        neighbor = r"""submodule lab-bgp-neighbor {
  belongs-to lab-bgp { prefix bgp; }
  leaf remote-port {
    type uint16;
    description "The port the peer uses, the configured port if this device initiated
                 the connection or\u00a0a different TCP port";
  }
}
"""
        sources = {"lab-bgp": main, "lab-bgp-neighbor": neighbor}
        with schema.compile_modules(sources, {"lab-bgp": []}) as compiled:
            self.assertEqual((compiled.implemented, compiled.errors), (("lab-bgp",), ()))
            self.assertEqual(
                compiled.warnings,
                ("lab-bgp-neighbor line 6: kept the backslash of an unknown escape in a double-quoted string",),
            )
            self.assertIn("lab-bgp:remote-port", compiled.index())

    def test_rejected_module_is_left_out_and_reported(self):
        bad = 'module lab-bad { namespace "urn:lab:bad"; prefix bad; import lab-sys { prefix sys; } deviation "/sys:system/sys:nope" { deviate not-supported; } }'
        sources = {**SOURCES, "lab-bad": bad}
        with schema.compile_modules(sources, {"lab-sys": [], "lab-bad": []}) as compiled:
            self.assertEqual(compiled.implemented, ("lab-sys",))
            self.assertTrue(compiled.errors[0].startswith("lab-bad: "))
            self.assertIn("lab-sys:system/hostname", compiled.index())


class TestSourceRevision(unittest.TestCase):
    def test_source_revision_is_newest_and_ignores_comments(self):
        source = (
            'module m { /* revision 2099-01-01; */ revision "2024-01-01"; revision 2025-06-30 { description "x"; } }'
        )
        self.assertEqual(schema.source_revision(source), "2025-06-30")
        self.assertIsNone(schema.source_revision("module m { }"))
