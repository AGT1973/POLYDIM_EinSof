import pytest
pytestmark = pytest.mark.slow
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pmtp.pmtp_admissibility import PmtpAdmissibilityGate
from pmtp.pmtp_stiefel import PmtpStiefelAdapter
from pmtp.polydim_anchors import generate_anchors_v1, load_and_verify_anchors_v1


class TestRound3AutonomyGate3Gbnf(unittest.TestCase):
    def test_gate3_degenerate_spectrum_rejected_and_good_accepted(self):
        gate = PmtpAdmissibilityGate(min_sv_gap=1e-4, max_cond=1e6)
        rng = np.random.default_rng(7)
        U, _, _, _ = PmtpStiefelAdapter.polar_safe_v2(rng.standard_normal((32, 3)))

        # Strict singular-value separation (opt-in) rejects repeated singular values -> REJECTED_GATE3_DEGENERATE_SPECTRUM
        ok_deg, _, reason_deg = gate.validate_anchor_spectrum(U, require_distinct_sv=True)
        self.assertFalse(ok_deg)
        self.assertIn("REJECTED_GATE3_DEGENERATE_SPECTRUM", reason_deg)

        # Ill-conditioned operator (cond = 1e8 > 1e6) -> rejected in both validate_anchor_spectrum and evaluate
        ill = U * np.array([1.0, 0.5, 1e-8])[None, :]
        ok_ill, _, reason_ill = gate.validate_anchor_spectrum(ill, require_distinct_sv=True)
        self.assertFalse(ok_ill)
        self.assertIn("REJECTED_GATE3_DEGENERATE_SPECTRUM", reason_ill)
        verdict_bad = gate.evaluate(U, reference=U, mode="basis_fixed", anchor_operator=ill)
        self.assertFalse(verdict_bad.admitted)
        self.assertIn("REJECTED_GATE3_DEGENERATE_SPECTRUM", verdict_bad.reason)

        # Well-conditioned separated operator -> accepted
        good_op = U * np.array([1.0, 1.3, 1.6])[None, :]
        verdict_ok = gate.evaluate(U, reference=U, mode="basis_fixed", anchor_operator=good_op)
        self.assertTrue(verdict_ok.admitted)

    def test_polydim_anchors_v1_sha256_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            npz_p, man_p, manifest = generate_anchors_v1(td_path, dim_d=32, rank_k=4)
            self.assertTrue(npz_p.exists())
            self.assertTrue(man_p.exists())
            basis, op, loaded_man = load_and_verify_anchors_v1(td_path)
            self.assertEqual(basis.shape, (32, 4))
            self.assertEqual(loaded_man["sha256"], manifest["sha256"])

            # Tamper manifest sha256 -> fail-closed PermissionError
            tampered = dict(loaded_man)
            tampered["sha256"] = "0" * 64
            man_p.write_text(json.dumps(tampered), encoding="utf-8")
            with self.assertRaises(PermissionError):
                load_and_verify_anchors_v1(td_path)

    def test_mathesis_gbnf_covers_primer_ejecutable(self):
        gbnf_text = (ROOT / "einsof_mvm_lab" / "mathesis.gbnf").read_text(encoding="utf-8")
        for req_rule in ("root ::=", "opcode ::=", "halt-line ::=", "SYMPLECTIC_COVARIANT_UK", "COLLAPSE_MMIO", "HALT_EQUILIBRIUM"):
            self.assertIn(req_rule, gbnf_text)

        defined_opcodes = set(re.findall(r'"([A-Z][A-Z0-9_]+)"', gbnf_text))
        primer_lines = (ROOT / "primer_ejecutable.mth").read_text(encoding="utf-8").splitlines()
        for ln in primer_lines:
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            op = s.split("|")[0].strip()
            self.assertIn(op, defined_opcodes, msg=f"Opcode {op} missing from mathesis.gbnf")

    def test_polydim_mcp_unified_stdio_handshake_and_tools(self):
        reqs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "mathesis_duck_eval",
                    "arguments": {
                        "mth_source": "RETRACT_STIEFEL|DEST=0x1000|D=16|K=2\nHALT_EQUILIBRIUM",
                        "dim_d": 16,
                        "rank_k": 2,
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "mathesis_duck_eval",
                    "arguments": {"mth_source": "SYMPLECTIC_COVARIANT_UK|DEST=0x1000|D=15\nHALT_EQUILIBRIUM", "dim_d": 16, "rank_k": 2},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "pmtp_admissibility_check",
                    "arguments": {
                        "matrix": [[1.0, 0.0], [0.0, 1.0], [0.0, 0.0], [0.0, 0.0]],
                        "reference": [[0.0, 1.0], [-1.0, 0.0], [0.0, 0.0], [0.0, 0.0]],
                        "mode": "grassmann_quotient",
                    },
                },
            },
        ]
        stdin_payload = "\n".join(json.dumps(r) for r in reqs) + "\n"
        proc = subprocess.run(
            [sys.executable, str(ROOT / "mcp_servers" / "polydim_mcp_unified.py")],
            input=stdin_payload,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=25,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        resps = [json.loads(line) for line in proc.stdout.strip().splitlines()]
        self.assertEqual(len(resps), 5)
        self.assertEqual(resps[0]["result"]["serverInfo"]["name"], "polydim-mcp")
        tool_names = {t["name"] for t in resps[1]["result"]["tools"]}
        self.assertTrue({"mvm_ingest_md", "mvm_ingest_json", "mathesis_duck_eval", "pmtp_admissibility_check"}.issubset(tool_names))

        r3_body = json.loads(resps[2]["result"]["content"][0]["text"])
        self.assertTrue(r3_body["ok"])
        self.assertTrue(r3_body["halt_reached"])

        r4_body = json.loads(resps[3]["result"]["content"][0]["text"])
        self.assertFalse(r4_body["ok"])
        self.assertEqual(r4_body["error"]["code"], "PARITY_VIOLATION")
        self.assertIsNotNone(r4_body["error"]["repair_hint"])

        r5_body = json.loads(resps[4]["result"]["content"][0]["text"])
        self.assertTrue(r5_body["admitted"])
        self.assertEqual(r5_body["reason"], "ADMITTED_GRASSMANN_QUOTIENT")


if __name__ == "__main__":
    unittest.main()
