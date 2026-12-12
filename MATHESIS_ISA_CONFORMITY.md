# Mathesis ISA Conformity Matrix (`MathesisDuckVM` vs `mthc.py` AOT)

| Opcode | `MathesisDuckVM` (`--interpret`) | `mthc.py` AOT (`win64`/`elf64`) | Constraints / Notes |
| :--- | :---: | :---: | :--- |
| `RETRACT_STIEFEL` / `RETRACT_STIEFEL_MAT` | YES | YES | Polar retraction onto `St(k, D)`, defect `<= 1e-12` |
| `SYMPLECTIC_COVARIANT_UK` | YES | YES | Requires even `D % 2 == 0`; symplectic `(q, p)` block rotation + Stiefel retraction |
| `ROT_SYMPLECTIC_UK`, `ROT_LIE_SO`, `EXP_SE3`, `SYMPLECTIC_STEP` | YES | YES | Givens SO(2) pairwise rotation + Stiefel retraction |
| `COLLAPSE_MMIO`, `COLLAPSE_1D_MMIO` | YES | YES | Exact Neumaier norm reduction + Stiefel projection |
| `DIALECTIC_LYAPUNOV`, `LOGIC_JOIN_SPAN` | YES | YES | Convex span join + polar retraction |
| `LOGIC_ORTHO_NOT` | YES | YES | Orthogonal complement `B - A(A^T B)` + polar retraction |
| `LOGIC_MEET_PROJ`, `TANGENT_PROJECTION`, `PROJECT_GRASSMANN` | YES | YES | Subspace projection `A(A^T B)` + polar retraction |
| `LOGIC_SASAKI_IMPL` | YES | YES | Sasaki quantum implication + optional retraction |
| `LOGIC_FALSUM_GATE` | YES | YES | Overlap threshold gate (`TAU >= 0`) |
| `ASSERT_STIEFEL` | YES | YES | Fail-closed orthogonality check `<= 1e-12` |
| `NEUMAIER_REDUCE` | YES | YES | Exact `math.fsum` / Neumaier reduction + retraction |
| `HALT_EQUILIBRIUM` | YES | YES | Mandatory terminal opcode for `halt_reached=True` |
| `PMTP_TELEPATHY`, `CLIFFORD_MULT`, `LOG_SE3` | AOT/Bridge | YES | Emitted by AOT backend; not executed in DuckVM core subset |

## `primer_ejecutable.mth` Status
- Verified under `mthc.py --interpret primer_ejecutable.mth` (Exit Code 0, `halt_reached=True`, `max_stiefel_defect <= 1e-12`).
