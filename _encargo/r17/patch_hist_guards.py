"""Convierte if not _hist_rejected... en assertFalse + if True."""
from __future__ import annotations

from pathlib import Path

P = Path(__file__).resolve().parents[2] / "DayZSandbox_dev" / "qa" / "tests" / "test_s_mapa_offline.py"
text = P.read_text(encoding="utf-8")
text = text.replace(
    "if not _hist_rejected_new_sea_level(",
    "self.assertFalse(_hist_rejected_new_sea_level(",
)
# the original was if not F(x):  now self.assertFalse(F(x):  need ) -> ), "hist unaccredited"); if True:
# too dumb. revert this approach.
print("no")
