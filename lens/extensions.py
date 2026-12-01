"""Load an organisation's own customizations without editing Lens's files.

An extension is a Python module with a ``setup(app, ctx)`` function. Lens imports
``lens_custom`` if it exists, or the modules listed in ``LENS_EXTENSIONS``
(comma-separated). Keeping changes in an extension means upstream updates merge
without conflicts. See docs/customizing-and-upgrading.md.

What an extension gets:

- Routes it registers with ``@app.route`` take precedence over Lens's own, so it
  can replace or switch off a page.
- A ``templates/`` folder next to the module overrides Lens templates of the same
  name; a ``static/`` folder is searched before Lens's own static files.
- ``ctx`` holds Lens's services (``store``, ``config``, ``sync_worker``,
  ``writer``) for wrapping, and ``lens.hosts.register_host_adapter`` adds host kinds.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
from pathlib import Path
from typing import Any

from jinja2 import ChoiceLoader, FileSystemLoader

DEFAULT_MODULE = "lens_custom"


def extension_modules() -> list[str]:
    raw = os.environ.get("LENS_EXTENSIONS")
    if raw is None:
        return [DEFAULT_MODULE]
    return [name.strip() for name in raw.split(",") if name.strip()]


def load_extensions(app: Any, ctx: Any) -> list[str]:
    """Import each extension and call its setup(app, ctx). Returns the names loaded."""
    explicit = "LENS_EXTENSIONS" in os.environ
    loaded: list[str] = []
    for name in extension_modules():
        try:
            spec = importlib.util.find_spec(name)
        except (ImportError, ValueError):
            spec = None
        if spec is None:
            if explicit:
                raise RuntimeError(f"Extension module {name!r} listed in LENS_EXTENSIONS could not be found")
            continue
        module = importlib.import_module(name)
        setup = getattr(module, "setup", None)
        if setup is None:
            # e.g. the lens_custom/ folder Lens ships with only a README in it.
            if explicit:
                raise RuntimeError(f"Extension module {name!r} has no setup(app, ctx) function")
            continue

        module_dir = Path(module.__file__).resolve().parent if getattr(module, "__file__", None) else None
        if module_dir is not None:
            templates = module_dir / "templates"
            if templates.is_dir():
                app.jinja.loader = ChoiceLoader([FileSystemLoader(str(templates)), app.jinja.loader])
            static = module_dir / "static"
            if static.is_dir():
                app.static_dirs.insert(0, static)

        before = len(app._routes)
        setup(app, ctx)
        added = app._routes[before:]
        del app._routes[before:]
        app._routes[:0] = added
        loaded.append(name)
    return loaded
