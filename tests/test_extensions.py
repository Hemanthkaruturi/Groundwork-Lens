"""Extensions: an organisation's code loads without edits to Lens's own files."""

from __future__ import annotations

import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from lens.app import create_app
from lens.hosts import _EXTRA_ADAPTERS, adapter_for_host
from lens.wsgi import TestClient

EXTENSION_SOURCE = textwrap.dedent(
    """
    from lens.hosts import register_host_adapter
    from lens.hosts.local_git import LocalGitAdapter


    def setup(app, ctx):
        @app.route("/healthz", methods=("GET",))
        def replaced_healthz(req):
            return app.json({"ok": True, "from": "extension"})

        @app.route("/org/hello", methods=("GET",))
        def hello(req):
            return app.render("hello.html", name="org")

        register_host_adapter("acme", lambda host: LocalGitAdapter(root_dir=host["base_url"]))
    """
)


class ExtensionLoadingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        pkg = root / "pkgs" / "acme_lens"
        (pkg / "templates").mkdir(parents=True)
        (pkg / "static").mkdir()
        (pkg / "__init__.py").write_text(EXTENSION_SOURCE)
        (pkg / "templates" / "hello.html").write_text("hello {{ name }}")
        (pkg / "static" / "style.css").write_text("/* org theme */")
        sys.path.insert(0, str(root / "pkgs"))
        self.data_dir = root / "data"

    def tearDown(self) -> None:
        sys.path.remove(str(Path(self.tmp.name) / "pkgs"))
        sys.modules.pop("acme_lens", None)
        _EXTRA_ADAPTERS.pop("acme", None)
        self.tmp.cleanup()

    def test_extension_routes_templates_static_and_hosts(self) -> None:
        with mock.patch.dict(os.environ, {"LENS_EXTENSIONS": "acme_lens"}):
            app = create_app(self.data_dir, start_worker=False)
        client = TestClient(app)
        self.assertEqual(app.ctx.extensions, ["acme_lens"])

        status, _, body = client.get("/healthz")
        self.assertEqual(status, 200)
        self.assertIn(b"extension", body)

        status, _, body = client.get("/org/hello")
        self.assertEqual((status, body), (200, b"hello org"))

        status, _, body = client.get("/static/style.css")
        self.assertEqual((status, body), (200, b"/* org theme */"))
        status, _, _ = client.get("/static/lens.js")
        self.assertEqual(status, 200)
        status, _, _ = client.get("/static/../__init__.py")
        self.assertEqual(status, 404)

        adapter = adapter_for_host({"kind": "acme", "base_url": self.tmp.name})
        self.assertEqual(adapter.kind, "local")
        app.ctx.close()

    def test_missing_extension_named_in_env_fails_loudly(self) -> None:
        with mock.patch.dict(os.environ, {"LENS_EXTENSIONS": "no_such_extension"}):
            with self.assertRaises(RuntimeError):
                create_app(self.data_dir, start_worker=False)

    def test_shipped_lens_custom_folder_without_setup_is_ignored(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "LENS_EXTENSIONS"}
        with mock.patch.dict(os.environ, env, clear=True):
            app = create_app(self.data_dir, start_worker=False)
        self.assertEqual(app.ctx.extensions, [])
        app.ctx.close()


if __name__ == "__main__":
    unittest.main()
