import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

import pytest
pytestmark = pytest.mark.slow

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from einsof_mvm_lab.mathesis_duck_vm import DuckVmRuntimeError, MathesisDuckVM


class TestRound1DuckVmConformity(unittest.TestCase):
    def test_primer_ejecutable_interpret_cli_and_vm(self):
        src = (ROOT / "primer_ejecutable.mth").read_text(encoding="utf-8")
        vm = MathesisDuckVM()
        regs, receipt = vm.eval_mth(src, default_d=32, default_k=2, required_output_reg="0x2000")
        self.assertEqual(receipt.status, "PASS")
        self.assertTrue(receipt.halt_reached)
        self.assertLessEqual(receipt.max_stiefel_defect, 1e-12)
        self.assertIn("0x2000", regs)

        proc = subprocess.run(
            [sys.executable, str(ROOT / "mthc.py"), "--interpret", str(ROOT / "primer_ejecutable.mth")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)

    def test_symplectic_covariant_parity_and_structured_error_json(self):
        vm = MathesisDuckVM()
        with self.assertRaises(DuckVmRuntimeError) as ctx:
            vm.eval_mth("SYMPLECTIC_COVARIANT_UK|DEST=0x1000|D=15|THETA=0.05\nHALT_EQUILIBRIUM", default_d=16, default_k=2)
        payload = json.loads(ctx.exception.to_json())
        self.assertEqual(payload["code"], "PARITY_VIOLATION")
        self.assertEqual(payload["opcode"], "SYMPLECTIC_COVARIANT_UK")
        self.assertIsNotNone(payload["repair_hint"])

        with self.assertRaises(DuckVmRuntimeError) as ctx2:
            vm.eval_mth("LOG_SE3|DEST=0x1000|D=16\nHALT_EQUILIBRIUM", default_d=16, default_k=2)
        payload2 = json.loads(ctx2.exception.to_json())
        self.assertEqual(payload2["code"], "UNSUPPORTED_OPCODE")
        self.assertEqual(payload2["opcode"], "LOG_SE3")

    @pytest.mark.slow
    def test_hello_polydim_executes_cleanly(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "hello_polydim.py")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("[OK] hello_polydim.py passed", proc.stdout)


if __name__ == "__main__":
    unittest.main()
