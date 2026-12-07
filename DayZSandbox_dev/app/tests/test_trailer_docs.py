"""Documentos de escena del rodaje del tráiler (plans/2026-12-04-rodaje-trailer.md): válidos con el catálogo M1."""
import json
import unittest
from pathlib import Path

from app.backend.validate import validate

ROOT = Path(__file__).resolve().parents[2]
DOCS = sorted((ROOT / "fixtures" / "trailer").glob("trailer-*.json"))


class TrailerDocs(unittest.TestCase):
    def test_hay_tres_documentos(self):
        self.assertEqual([p.name for p in DOCS],
                         ["trailer-a-aereos.json", "trailer-b-base-dia.json", "trailer-c-noche.json"])

    def test_validos_con_el_catalogo(self):
        catalog = json.loads((ROOT / "fixtures" / "catalog-m1.json").read_text(encoding="utf-8"))
        for path in DOCS:
            with self.subTest(doc=path.name):
                doc = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(validate(doc, catalog), [])

    def test_ids_de_documento_distintos(self):
        ids = [json.loads(p.read_text(encoding="utf-8"))["doc_id"] for p in DOCS]
        self.assertEqual(len(set(ids)), len(ids))


if __name__ == "__main__":
    unittest.main()
