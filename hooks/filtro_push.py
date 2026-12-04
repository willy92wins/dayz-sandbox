"""Filtro antes de cada push a origin (repo público de M1, 24-nov): para si lo que se añade lleva datos personales.

Mira las líneas añadidas de `git diff --text <base> <head>` y los mensajes de los commits del rango. Para (rc 1) si
aparece:
- `steamID=` seguido de 17 dígitos, o un steamID64 suelto (7656119 + 10 dígitos);
- `C:\\Users\\` o `C:/Users/`;
- OneDrive;
- `.claude` como carpeta;
- un correo (salvo noreply@anthropic.com).
Imprime fichero, línea y motivo, con el valor tapado. rc 0 si no hay nada, 2 si git falla.
Uso: C:\\Python314\\python.exe -B -I filtro_push.py <repo> <base> <head>
"""
import re
import subprocess
import sys

PATS = [
    ("steamID", re.compile(r"steamID=\d{17}")),
    ("steamID64", re.compile(r"(?<!\d)7656119\d{10}(?!\d)")),
    ("ruta de usuario", re.compile(r"[A-Za-z]:[\\/]+Users[\\/]", re.I)),
    ("OneDrive", re.compile(r"OneDrive", re.I)),
    (".claude", re.compile(r"(^|[\\/\s\"'])\.claude([\\/]|$)", re.M)),
    ("correo", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
]
PERMITIDOS = {"noreply@anthropic.com"}
# El propio filtro y su test mencionan a proposito los patrones que bloquean.
SKIP_FILES = {"hooks/filtro_push.py", "hooks/test_filtro_push.py"}
# Dominios reservados para ejemplos y pruebas (RFC 2606 y 6761): no son de nadie (24-nov, falsos positivos en fixtures).
RESERVADOS = ("example.com", "example.net", "example.org")
TLD_RESERVADOS = (".invalid", ".test", ".example", ".localhost", ".local")  # .local: RFC 6762 (mDNS), 30-nov


def correo_permitido(correo):
    correo = correo.lower()
    if correo in PERMITIDOS or correo.endswith("@users.noreply.github.com"):
        return True
    dominio = correo.rsplit("@", 1)[-1]
    if any(dominio == r or dominio.endswith("." + r) for r in RESERVADOS):
        return True
    return any(dominio.endswith(t) for t in TLD_RESERVADOS)


def hallazgos(texto):
    out = []
    # Un CR suelto parte la línea igual que un LF (#38): `$` con re.M lo ve como fin de línea.
    texto = texto.replace("\r", "\n")
    for nombre, pat in PATS:
        for m in pat.finditer(texto):
            # El patrón de correo es ASCII: si el dominio sigue con letras Unicode, .local deja de ser el final (#38).
            if nombre == "correo" and not re.match(r"[\w.-]", texto[m.end():m.end() + 1]) \
                    and correo_permitido(m.group(0)):
                continue
            out.append(nombre)
    return out


def git(repo, *a):
    r = subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "safe.directory=*", *a], cwd=repo,
                       capture_output=True)
    if r.returncode != 0:
        print("git falla:", r.stderr.decode("utf-8", "replace")[:400])
        sys.exit(2)
    return r.stdout.decode("utf-8", "replace")


def main():
    # La consola de Windows no sabe escribir toda ruta (U+2028): sin esto el filtro para, pero muere sin decir por que.
    sys.stdout.reconfigure(errors="backslashreplace")
    repo, base, head = sys.argv[1:4]
    total = 0
    fichero = "?"
    linea = 0
    en_hunk = False
    # Prefijos fijos: con diff.noprefix=true la ruta b/x pasaba por x (#38).
    diff = git(repo, "diff", "--text", "--unified=0", "--src-prefix=a/", "--dst-prefix=b/", f"{base}..{head}")
    for raw in diff.split("\n"):
        if raw.endswith("\r"):
            raw = raw[:-1]
        if raw.startswith("diff --git "):
            en_hunk = False
            continue
        if raw.startswith("@@"):
            en_hunk = True
            m = re.search(r"\+(\d+)", raw)
            linea = int(m.group(1)) if m else 0
            continue
        if raw.startswith("+++ ") and not en_hunk:
            fichero = raw[6:] if raw.startswith("+++ b/") else raw[4:]
            continue
        if fichero.replace("\\", "/") in SKIP_FILES:
            continue
        if raw.startswith("+"):
            for h in hallazgos(raw[1:]):
                total += 1
                print(f"PARA: {fichero}:{linea}: {h}")
            linea += 1
    # -z separa los commits con NUL, que no cabe en un mensaje; un \x01 del cuerpo ya no corta el log (#38).
    for msg in git(repo, "log", "-z", "--format=%H%n%B", f"{base}..{head}").split("\x00"):
        if "\n" not in msg:
            continue
        sha, body = msg.split("\n", 1)
        for h in hallazgos(body):
            total += 1
            print(f"PARA: mensaje del commit {sha[:9]}: {h}")
    print(f"filtro_push {base[:9]}..{head[:9]}: {total} hallazgo(s)")
    sys.exit(1 if total else 0)


if __name__ == "__main__":
    main()
