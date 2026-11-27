"""Hallazgos de implementación S3: validación de slot contra el config vanilla heredado."""

from pathlib import Path
import unittest

QA_DIR = Path(__file__).resolve().parents[1]
X_ACTOR = QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_X_Actor.c"


class TestS3ImplSafety(unittest.TestCase):
    def test_item_fits_slot_walks_config_base_and_scalar_inventory_slot(self):
        src = X_ACTOR.read_text(encoding="utf-8")
        start = src.find("bool ItemFitsSlot(")
        self.assertGreater(start, 0, "ItemFitsSlot missing")
        body = src[start:src.find("void BeginOp(", start)]
        self.assertIn("ConfigGetBaseName", body)
        self.assertIn("ConfigGetTextArray", body)
        self.assertIn("ConfigGetText(", body)
        self.assertIn("inventorySlot", body)
        self.assertNotIn(
            'ConfigGetTextArray("CfgVehicles " + itemClass + " inventorySlot"',
            body,
        )
