"""La web en ingles: nada sin traducir, huecos iguales y ningun texto en español fuera de `tr()`."""
import pathlib
import re
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from i18n_extract import WEB, backend_templates, web_keys  # noqa: E402

PAIR = re.compile(r"^  '((?:[^'\\]|\\.)*)':\s*'((?:[^'\\]|\\.)*)',$", re.M)


def _table(name):
    text = (WEB / "en.ts").read_text(encoding="utf-8")
    body = text.split("export const %s:" % name, 1)[1].split("\n};", 1)[0]
    pairs = PAIR.findall(body)
    return pairs, {_un(k): _un(v) for k, v in pairs}


def _un(s):
    return s.replace("\\'", "'").replace("\\n", "\n").replace("\\\\", "\\")


def _holes(s):
    return sorted(re.findall(r"\{\d\}", s))


def _covered(message, table):
    """Lo mismo que `trMsg`: una plantilla cubre a otra mas concreta."""
    return any(re.fullmatch(
                            "[\\s\\S]*?".join(re.escape(p) for p in re.split(r"\{\d\}", es)), message)
               for es in table)


class WebI18n(unittest.TestCase):
    def test_every_text_of_the_web_has_english_and_none_is_left_over(self):
        _, en = _table("EN")
        keys = web_keys()
        self.assertGreater(len(keys), 400)
        self.assertEqual(sorted(keys - set(en)), [], "sin traducir")
        self.assertEqual(sorted(set(en) - keys), [], "ya no se usan")

    def test_every_backend_message_has_english(self):
        _, en = _table("EN_BACKEND")
        templates = backend_templates()
        self.assertGreater(len(templates), 150)
        self.assertEqual(sorted(m for m in templates if not _covered(m, en)), [])

    def test_the_holes_and_the_outer_spaces_match(self):
        for name in ("EN", "EN_BACKEND"):
            pairs, en = _table(name)
            self.assertEqual(len(pairs), len(en), "claves repetidas en " + name)
            for es, text in en.items():
                self.assertTrue(text.strip(), es)
                self.assertEqual(_holes(es), _holes(text), es)
                self.assertEqual(es[:1] == " ", text[:1] == " ", es)
                self.assertEqual(es[-1:] == " ", text[-1:] == " ", es)
                self.assertNotRegex(text, r"[áéíóúñ¿¡«»]", es)

    def test_no_spanish_text_outside_tr(self):
        bad = []
        for path in WEB.rglob("*.ts*"):
            if path.name == "en.ts":
                continue
            text = path.read_text(encoding="utf-8")
            text = re.sub(r"/\*[\s\S]*?\*/|(?<!:)//[^\n]*", "", text)
            text = re.sub(r"\btr\(\s*'(?:[^'\\]|\\.)*'", "tr(", text)
            for m in re.finditer(r"[^\n]*[áéíóúñ¿¡«»][^\n]*", text):
                if "'Español'" not in m.group(0):
                    bad.append("%s: %s" % (path.name, m.group(0).strip()[:120]))
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
