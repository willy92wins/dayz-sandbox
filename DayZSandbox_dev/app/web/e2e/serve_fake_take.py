"""Fixture de Playwright: sirve la web compilada con el bridge y los dos peers de FakeMod."""
import json
import os
import secrets
import sys
import tempfile
import threading
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]
ROOT = WEB.parents[1]
sys.path.insert(0, str(ROOT))

from app.backend.server import Backend
from app.backend.store import Store
from app.launcher.studio import first_scene
from app.tests.fake_mod import FakeMod
from app.tests.fake_world import FakeWorld


def main():
    fixtures = ROOT / "fixtures"
    if "primera-escena" in sys.argv:
        doc = first_scene(True)
    else:
        doc = json.loads((fixtures / "escena-basica-cine.json").read_text(encoding="utf-8"))
        # Dos caminos elegibles permiten comprobar una selección distinta de la de serie.
        path = doc["cameras"][1]
        doc["cameras"].append(dict(path, id="cam-04", name="Plano largo",
                                   keys=[path["keys"][0], dict(path["keys"][-1], t=30)]))
        doc["next"]["cam"] = 5
    catalog = json.loads((fixtures / "catalog-m1.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="dsbx-preparacion-") as tmp, open(os.devnull, "w") as log:
        scene = Path(tmp) / "scene.json"
        scene.write_text(json.dumps({"rev": 1, "doc": doc}), encoding="utf-8")
        peer_key = secrets.token_urlsafe(32)
        backend = Backend(Store(str(scene), catalog), os.environ["DSBX_HUMAN_KEY"], secrets.token_urlsafe(32),
                          web_root=str(WEB / "dist"), profile_path=str(Path(tmp) / "profile.json"),
                          bridge_port=0, peer_key=peer_key, log=log,
                          bridge_kwargs={"hold_ms": 150, "sweep_ms": 50, "read_retry_ms": (50, 100, 200)})
        backend.env_live.client_date_s = 0  # el juego simulado no tiene el ciclo de 15 s
        report_error = backend.httpd.handle_error

        def report_unexpected_error(request, address):
            if not isinstance(sys.exc_info()[1], ConnectionError):
                report_error(request, address)

        backend.httpd.handle_error = report_unexpected_error
        thread = threading.Thread(target=backend.serve_forever, daemon=True)
        thread.start()
        try:
            with FakeMod("http://127.0.0.1:%d" % backend.bridge.port, peer_key,
                         world=FakeWorld(), actor_engine="expansion",
                         maintenance_ms=20, catalog_page_size=200) as fake:
                if not fake.wait_ready(timeout=15):
                    raise RuntimeError("El mod falso no está listo")
                print(backend.port, flush=True)
                for line in sys.stdin:
                    command = line.strip()
                    if command in ("marks-bad", "marks-ok"):
                        fake.take.fail_checks = ["marks"] if command == "marks-bad" else []
                    elif command == "weather-diff":
                        fake.env.drift = {"over_m": 200}
                    else:
                        raise ValueError("Orden de fixture desconocida")
                    print("ok", flush=True)
        finally:
            backend.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
