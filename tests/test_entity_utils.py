from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "extractors"))

from entity_utils import extract_entity_tuples


class EntityUtilsTests(unittest.TestCase):
    def test_extracts_generic_class_declarations_and_calls(self) -> None:
        entities = extract_entity_tuples(
            "class PaymentGateway: pass\nclient = PaymentGateway()"
        )

        self.assertIn(("CLASS", "PaymentGateway"), entities)
        self.assertNotIn(("FUNCTION", "PaymentGateway"), entities)


if __name__ == "__main__":
    unittest.main()
