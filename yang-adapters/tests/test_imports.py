import subprocess
import sys
import unittest

MODULES = ("yang_adapters.discovery", "yang_adapters.schema", "yang_adapters.paths", "yang_adapters.adapters")


class TestImportOrder(unittest.TestCase):
    def test_each_module_imports_first_in_a_fresh_interpreter(self):
        for module in MODULES:
            with self.subTest(module=module):
                result = subprocess.run([sys.executable, "-c", f"import {module}"], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
