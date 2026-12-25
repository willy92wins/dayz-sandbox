"""Plantillas de los mensajes del backend que pueden acabar en la web ({0}, {1}… en los huecos)."""
import ast
import pathlib
import re

BACKEND = pathlib.Path(__file__).resolve().parents[1] / "backend"
# Solo salen por la consola del backend al arrancar, o nunca salen de el.
CONSOLE = re.compile(
    r"debe ser no vacia$|^bridge event|deben ser distintas y no vac|^Backend local de|^puerto del bridge|"
    r"^Escuchando en|^Bridge dsbx1 en|^No se puede abrir la escena|^almacen |^fixture |^no existe el almacen|"
    r"^horizon debe|^build_plan:|^expected debe|^cada actor esperado|sin doc_id$|no puede ser el mismo fichero|^default-src|^id: ")


def _template(node):
    """Texto de un literal, f-string, `%` o suma, con marcas de hueco; None si no hay texto."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "\0" for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        left = _template(node.left)
        return None if left is None else re.sub(r"%[sdr]", "\0", left)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _template(node.left), _template(node.right)
        if left is None and right is None:
            return None
        return ("\0" if left is None else left) + ("\0" if right is None else right)
    return None


def _walk(node, out):
    body = getattr(node, "body", None)
    if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and body \
            and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body[0].value.value = None  # docstring
    text = _template(node)
    if text is not None:
        out.append(text)
        return
    for child in ast.iter_child_nodes(node):
        _walk(child, out)


def backend_templates():
    found = set()
    for path in sorted(BACKEND.glob("*.py")):
        texts = []
        _walk(ast.parse(path.read_text(encoding="utf-8")), texts)
        for text in texts:
            text = re.sub("\0+", "\0", text)
            if re.search(r"[A-Za-zÁ-ú`]{2,}[:']* [\0'(`a-zA-Zá-ú]", text) and not CONSOLE.search(text):
                parts = text.split("\0")
                found.add("".join(p + ("{%d}" % i if i < len(parts) - 1 else "") for i, p in enumerate(parts)))
    return found


WEB = BACKEND.parent / "web" / "src"
# Claves que llegan en una variable: `tr(x)`.
DYNAMIC = {
    "PASA", "FALLA", "INCONCLUSO", "objeto", "infectado", "animal", "actor", "conteo", "personaje",
    "vestuario", "marca", "escena", "lectura", "fecha", "hora", "nubes", "niebla", "lluvia", "viento", "nieve"}


def web_keys():
    """Textos en español que pide la web con `tr('…')`."""
    keys = set(DYNAMIC)
    for path in WEB.rglob("*.ts*"):
        if path.name not in ("en.ts", "i18n.ts"):
            for m in re.finditer(r"\btr\(\s*'((?:[^'\\]|\\.)*)'", path.read_text(encoding="utf-8")):
                keys.add(m.group(1).replace("\\'", "'").replace("\\n", "\n"))
    return keys
