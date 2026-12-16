"""Every server method a client script calls must exist and be whitelisted."""

import importlib
import os
import re

import frappe

from overhaul.tests.utils import OverhaulTestCase

APP_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
METHOD_RE = re.compile(r'(?:method:\s*|query:\s*|frappe\.call\(\s*|\.xcall\(\s*)"([a-z_][\w.]*)"')


def _iter_js_files():
	for root, _dirs, files in os.walk(APP_ROOT):
		# Build output (public/dist) is generated and may be stale; check the sources.
		if "node_modules" in root or "__pycache__" in root or f"{os.sep}dist" in root:
			continue
		for name in files:
			if name.endswith(".js"):
				yield os.path.join(root, name)


class TestJsServerContracts(OverhaulTestCase):
	def test_every_js_method_resolves_and_is_whitelisted(self):
		failures = []
		checked = 0

		from overhaul.setup.portal import WEB_FORM_CLIENT_SCRIPT

		sources = [(path, open(path, encoding="utf-8").read()) for path in _iter_js_files()]
		# The service-request web form's script is kept in Python.
		sources.append((os.path.join(APP_ROOT, "setup", "portal.py"), WEB_FORM_CLIENT_SCRIPT))

		for path, source in sources:
			for dotted in METHOD_RE.findall(source):
				if not dotted.startswith("overhaul."):
					continue
				checked += 1
				rel = os.path.relpath(path, APP_ROOT)
				module_path, _, attr = dotted.rpartition(".")
				try:
					module = importlib.import_module(module_path)
				except ImportError:
					failures.append(f"{rel}: no module {module_path!r} (for {dotted})")
					continue

				fn = getattr(module, attr, None)
				if fn is None:
					failures.append(f"{rel}: {module_path!r} has no attribute {attr!r}")
				elif fn not in frappe.whitelisted:
					failures.append(f"{rel}: {dotted} is not @frappe.whitelist()")

		self.assertTrue(checked, "no overhaul.* server calls found; the pattern is stale")
		self.assertEqual(failures, [], "broken JS -> server contracts:\n  " + "\n  ".join(failures))
