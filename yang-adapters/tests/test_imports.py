import pkgutil
import subprocess
import sys
import unittest

import yang_adapters

# Every module, so a new import cycle shows up whichever module a caller happens to import first.
MODULES = sorted(module.name for module in pkgutil.walk_packages(yang_adapters.__path__, "yang_adapters."))


class TestImportOrder(unittest.TestCase):
    def test_each_module_imports_first_in_a_fresh_interpreter(self):
        for module in MODULES:
            with self.subTest(module=module):
                result = subprocess.run([sys.executable, "-c", f"import {module}"], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
