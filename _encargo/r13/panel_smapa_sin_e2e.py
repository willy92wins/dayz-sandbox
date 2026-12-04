"""Panel de mutacion de S-mapa sin las e2e (orquestador, 26-nov): SMapaOracleOfflineTests menos test_e2e_*."""
import unittest
from tests import test_s_mapa_offline as _m


def load_tests(loader, standard_tests, pattern):
    suite = unittest.TestSuite()
    for name in loader.getTestCaseNames(_m.SMapaOracleOfflineTests):
        if not name.startswith("test_e2e"):
            suite.addTest(_m.SMapaOracleOfflineTests(name))
    return suite
