"""Conserva los directorios de prueba cuando se activa VERIF_R14_TMP."""

import os
from pathlib import Path
import tempfile


if directory := os.environ.get("VERIF_R14_TMP"):
    root = Path(directory).resolve()
    root.relative_to(Path(__file__).resolve().parent)
    root.mkdir(parents=True, exist_ok=True)
    tempfile.tempdir = str(root)

    class PreservedTemporaryDirectory(tempfile.TemporaryDirectory):
        def __init__(self, suffix=None, prefix=None, dir=None, ignore_cleanup_errors=False, *, delete=True):
            destination = Path(dir).resolve() if dir is not None else root
            destination.relative_to(root)
            super().__init__(suffix, prefix, destination, ignore_cleanup_errors, delete=False)

        def cleanup(self):
            self._finalizer.detach()

    tempfile.TemporaryDirectory = PreservedTemporaryDirectory
