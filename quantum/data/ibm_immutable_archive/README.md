# IBM Quantum Immutable Archive (`POLYDIM_EinSof`)

> **Why this archive exists:** IBM Cloud Quantum `open-instance` workloads expire after ~23–30 days
> and are **private** (they require IAM authentication of the submitting account at
> `https://quantum.cloud.ibm.com/workloads?search=<job_id>`, replacing the legacy `https://quantum.ibm.com/jobs/<job_id>` URL).
> Every payload below is preserved permanently with **QASM3 ISA circuits, raw per-bitstring counts, runtime metrics, and SHA-256 digests**.

- **Generated (UTC):** `2026-12-18T20:30:10.396838+00:00`
- **Files indexed:** `40`
- **Machine-readable manifest:** [`MANIFEST_SHA256.json`](./MANIFEST_SHA256.json)
- **Consolidated Heron r2 reproduction runner:** [`../../scripts/reproduce_all_paper_jobs_heron_r2.py`](../../scripts/reproduce_all_paper_jobs_heron_r2.py)

## Archived Payloads

| File | Job ID | Backend | Created | Shots | SHA-256 (prefix) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| [`dc31ab5hdvas73bn1h9g_ibm_kingston.json`](./dc31ab5hdvas73bn1h9g_ibm_kingston.json) | `dc31ab5hdvas73bn1h9g` | `ibm_kingston` | 2026-11-24 | — | `c26838172ee87932…` |
| [`dc32r8anj2vs73dhj8fg_ibm_marrakesh.json`](./dc32r8anj2vs73dhj8fg_ibm_marrakesh.json) | `dc32r8anj2vs73dhj8fg` | `ibm_marrakesh` | 2026-11-24 | — | `ec8550f707cd2025…` |
| [`dc48c3inj2vs73djlu60_ibm_fez.json`](./dc48c3inj2vs73djlu60_ibm_fez.json) | `dc48c3inj2vs73djlu60` | `ibm_fez` | 2026-11-26 | — | `050fada8dab064a9…` |
| [`dc50a1qnj2vs73dkr13g_ibm_fez.json`](./dc50a1qnj2vs73dkr13g_ibm_fez.json) | `dc50a1qnj2vs73dkr13g` | `ibm_fez` | 2026-11-27 | — | `3aafaf8f3c2c229d…` |
| [`dc65u6dhdvas73brvtp0_ibm_kingston.json`](./dc65u6dhdvas73brvtp0_ibm_kingston.json) | `dc65u6dhdvas73brvtp0` | `ibm_kingston` | 2026-11-29 | — | `5930569ef510f553…` |
| [`dcg2a58m0k8s738oiu1g_ibm_fez.json`](./dcg2a58m0k8s738oiu1g_ibm_fez.json) | `dcg2a58m0k8s738oiu1g` | `ibm_fez` | 2026-12-14 | — | `8b3da0a4bca26d44…` |
| [`heron_r2_20261218_ibm_fez_dcioross3rfc73ba02cg.json`](./heron_r2_20261218_ibm_fez_dcioross3rfc73ba02cg.json) | `dcioross3rfc73ba02cg` | `ibm_fez` | 2026-12-18 | 160768 | `9ef8da1bbd29dad0…` |
| [`heron_r2_20261218_ibm_kingston_dciorp4f4m3s73cdqecg.json`](./heron_r2_20261218_ibm_kingston_dciorp4f4m3s73cdqecg.json) | `dciorp4f4m3s73cdqecg` | `ibm_kingston` | 2026-12-18 | 160768 | `e11eafd9cfc1ea80…` |
| [`historical/ghz_scaling_marrakesh_dbm9glpkbkrc73cp3igg.json`](./historical/ghz_scaling_marrakesh_dbm9glpkbkrc73cp3igg.json) | `` | `ibm_marrakesh` | Nov 2026 (hist) | — | `33f70c7bff61b94b…` |
| [`historical/intra_qpu_einsof_result.json`](./historical/intra_qpu_einsof_result.json) | `dbkiat1kdqps7392h4tg` | `ibm_kingston` | Nov 2026 (hist) | 2048 | `a07be7e2f205a3d1…` |
| [`historical/job19_e8_marrakesh_raw_result.json`](./historical/job19_e8_marrakesh_raw_result.json) | `dbo7ieoqtr0c73ae46ng` | `ibm_marrakesh` | Nov 2026 (hist) | — | `65e4999a47bd89b7…` |
| [`historical/mermin_3q_marrakesh_dbm99558ft8s738ueesg.json`](./historical/mermin_3q_marrakesh_dbm99558ft8s738ueesg.json) | `dbm99558ft8s738ueesg` | `ibm_marrakesh` | Nov 2026 (hist) | 4000 | `51fd9603f8ef2e05…` |
| [`historical/mermin_5q_fez_dbmcj2l8mdtc73d7nuqg.json`](./historical/mermin_5q_fez_dbmcj2l8mdtc73d7nuqg.json) | `dbmcj2l8mdtc73d7nuqg` | `ibm_fez` | Nov 2026 (hist) | 64000 | `96575cbf1deb9007…` |
| [`historical/silicio_real_ibm_kingston_multiproblema.json`](./historical/silicio_real_ibm_kingston_multiproblema.json) | `dbkj659ffo6c73bbkp3g` | `IBM_ibm_kingston_156_QUBITS` | Nov 2026 (hist) | — | `f171b83fb4fef8f8…` |

## Fresh Dec-18-2026 Heron r2 Reproduction Headline (`ibm_fez` `dcioross3rfc73ba02cg`)

- **Mermin $N=5$ phase-aligned (16 circuits, 4,000 shots each):** `M5 = 13.6495` (classical bound `4.0`; historical Nov-2026 `dbmcj2l8mdtc73d7nuqg`: `13.364`).
- **Mermin $N=3$ GHZ (4 circuits, 4,000 shots each):** `M3 = 3.7030` (classical bound `2.0`; historical `ibm_marrakesh` `dbm99558ft8s738ueesg`: `3.656`).
- **GHZ Scaling Lower-Bound Fidelity ($N=3,5,8,12,16,20$):** `F_3=0.9521`, `F_5=0.8949`, `F_8=0.7440`, `F_12=0.4851`, `F_16=0.4026`, `F_20=0.3140`.
- **Intra-QPU Einsof Turing (`single_3q`, 2,048 shots):** coherent purity `0.913086` (`1870/2048`; historical `dbkiat1kdqps7392h4tg`: `0.92188`).
- **Gram $4\times 4$ (`dc48c3i` repro, 10 circuits, 2,048 shots):** diagonal `p_0000` = `0.9932, 0.9912, 0.9868, 0.9946`.
- **Toffoli X/Z (`dc50a1q` repro, 2 circuits, 4,096 shots):** `X p_000 = 0.537109`, `Z p_000 = 0.137695`.
- **Second Heron r2 node (`ibm_kingston` `dciorp4f4m3s73cdqecg`, DONE 2026-12-18):** Mermin $N=5$ `13.6105`, Mermin $N=3$ `3.6060`, GHZ $F_3=0.9185, F_5=0.8881, F_8=0.7550, F_{12}=0.5891, F_{16}=0.5175, F_{20}=0.3674$, Intra-QPU coherent purity `0.934570` (`1914/2048`), Gram diagonal `p_0000 = 0.9946, 0.9951, 0.9946, 0.9966`, Toffoli `X p_000 = 0.532471`, `Z p_000 = 0.128662`.


## Additional Live 2026-12-19 Captured Jobs (`live_20261219/`)

| File | Job ID | Backend | Created | Status | SHA-256 (prefix) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| [`live_20261219/dci0cs1kg2os73eiqhrg_ibm_fez.json`](./live_20261219/dci0cs1kg2os73eiqhrg_ibm_fez.json) | `dci0cs1kg2os73eiqhrg` | `ibm_fez` | 2026-12-17 | `DONE` | `dddaaeebecd6a1f5…` |
| [`live_20261219/dci0cscf4m3s73ccjjvg_ibm_kingston.json`](./live_20261219/dci0cscf4m3s73ccjjvg_ibm_kingston.json) | `dci0cscf4m3s73ccjjvg` | `ibm_kingston` | 2026-12-17 | `DONE` | `4daf4102d5304b0e…` |
| [`live_20261219/dci0pfks3rfc73b8qrs0_ibm_fez.json`](./live_20261219/dci0pfks3rfc73b8qrs0_ibm_fez.json) | `dci0pfks3rfc73b8qrs0` | `ibm_fez` | 2026-12-17 | `DONE` | `f4b6c18e3c39ad28…` |
| [`live_20261219/dci0pfsf4m3s73cck6q0_ibm_kingston.json`](./live_20261219/dci0pfsf4m3s73cck6q0_ibm_kingston.json) | `dci0pfsf4m3s73cck6q0` | `ibm_kingston` | 2026-12-17 | `DONE` | `423ccf461a274e88…` |
| [`live_20261219/dci11bpkg2os73eirmeg_ibm_fez.json`](./live_20261219/dci11bpkg2os73eirmeg_ibm_fez.json) | `dci11bpkg2os73eirmeg` | `ibm_fez` | 2026-12-17 | `DONE` | `92c2a19e8e5837ba…` |
| [`live_20261219/dci11c4f4m3s73cckoc0_ibm_kingston.json`](./live_20261219/dci11c4f4m3s73cckoc0_ibm_kingston.json) | `dci11c4f4m3s73cckoc0` | `ibm_kingston` | 2026-12-17 | `DONE` | `42b29036d2c3dce1…` |
| [`live_20261219/dci18j1kg2os73eis84g_ibm_fez.json`](./live_20261219/dci18j1kg2os73eis84g_ibm_fez.json) | `dci18j1kg2os73eis84g` | `ibm_fez` | 2026-12-17 | `DONE` | `bd8a92e34e2c1fa2…` |
| [`live_20261219/dci18j9kg2os73eis860_ibm_kingston.json`](./live_20261219/dci18j9kg2os73eis860_ibm_kingston.json) | `dci18j9kg2os73eis860` | `ibm_kingston` | 2026-12-17 | `DONE` | `eb89e8ae9972d006…` |
| [`live_20261219/dci1fum3bgfs73dmt04g_ibm_fez.json`](./live_20261219/dci1fum3bgfs73dmt04g_ibm_fez.json) | `dci1fum3bgfs73dmt04g` | `ibm_fez` | 2026-12-17 | `DONE` | `db9881b3043b2928…` |
| [`live_20261219/dci1g4u3bgfs73dmt0jg_ibm_kingston.json`](./live_20261219/dci1g4u3bgfs73dmt0jg_ibm_kingston.json) | `dci1g4u3bgfs73dmt0jg` | `ibm_kingston` | 2026-12-17 | `DONE` | `96febf6a564f4c1e…` |
| [`live_20261219/dci1nv4f4m3s73ccm7f0_ibm_fez.json`](./live_20261219/dci1nv4f4m3s73ccm7f0_ibm_fez.json) | `dci1nv4f4m3s73ccm7f0` | `ibm_fez` | 2026-12-17 | `DONE` | `42b208cd7f53e2bd…` |
| [`live_20261219/dci1nve3bgfs73dmtdsg_ibm_kingston.json`](./live_20261219/dci1nve3bgfs73dmtdsg_ibm_kingston.json) | `dci1nve3bgfs73dmtdsg` | `ibm_kingston` | 2026-12-17 | `DONE` | `da6437b769fae314…` |
| [`live_20261219/dci1vn4s3rfc73b8t7dg_ibm_fez.json`](./live_20261219/dci1vn4s3rfc73b8t7dg_ibm_fez.json) | `dci1vn4s3rfc73b8t7dg` | `ibm_fez` | 2026-12-17 | `DONE` | `71735a1c2f072b07…` |
| [`live_20261219/dci1vne3bgfs73dmtpg0_ibm_kingston.json`](./live_20261219/dci1vne3bgfs73dmtpg0_ibm_kingston.json) | `dci1vne3bgfs73dmtpg0` | `ibm_kingston` | 2026-12-17 | `DONE` | `85a012544664f2ac…` |
| [`live_20261219/dci27hcs3rfc73b8thn0_ibm_fez.json`](./live_20261219/dci27hcs3rfc73b8thn0_ibm_fez.json) | `dci27hcs3rfc73b8thn0` | `ibm_fez` | 2026-12-17 | `DONE` | `534b7ac77d28e379…` |
| [`live_20261219/dci27hkf4m3s73ccmstg_ibm_kingston.json`](./live_20261219/dci27hkf4m3s73ccmstg_ibm_kingston.json) | `dci27hkf4m3s73ccmstg` | `ibm_kingston` | 2026-12-17 | `DONE` | `c4b39dc85f9ee133…` |
| [`live_20261219/dci2im63bgfs73dmuhdg_ibm_fez.json`](./live_20261219/dci2im63bgfs73dmuhdg_ibm_fez.json) | `dci2im63bgfs73dmuhdg` | `ibm_fez` | 2026-12-17 | `DONE` | `aadcd4e602e5de04…` |
| [`live_20261219/dci2imcf4m3s73ccnam0_ibm_kingston.json`](./live_20261219/dci2imcf4m3s73ccnam0_ibm_kingston.json) | `dci2imcf4m3s73ccnam0` | `ibm_kingston` | 2026-12-17 | `DONE` | `ba29aec1ebb83103…` |
| [`live_20261219/dci2qohkg2os73eiumng_ibm_fez.json`](./live_20261219/dci2qohkg2os73eiumng_ibm_fez.json) | `dci2qohkg2os73eiumng` | `ibm_fez` | 2026-12-17 | `DONE` | `db988f09e564d2e1…` |
| [`live_20261219/dci2qopkg2os73eiumog_ibm_kingston.json`](./live_20261219/dci2qopkg2os73eiumog_ibm_kingston.json) | `dci2qopkg2os73eiumog` | `ibm_kingston` | 2026-12-17 | `DONE` | `fb90391bd0cec66e…` |
| [`live_20261219/dci32iss3rfc73b8unjg_ibm_fez.json`](./live_20261219/dci32iss3rfc73b8unjg_ibm_fez.json) | `dci32iss3rfc73b8unjg` | `ibm_fez` | 2026-12-17 | `DONE` | `934c4785bb00fd4b…` |
| [`live_20261219/dci32j63bgfs73dmv9jg_ibm_kingston.json`](./live_20261219/dci32j63bgfs73dmv9jg_ibm_kingston.json) | `dci32j63bgfs73dmv9jg` | `ibm_kingston` | 2026-12-17 | `DONE` | `d497d847174571d9…` |
| [`live_20261219/dci3a8sf4m3s73ccobvg_ibm_kingston.json`](./live_20261219/dci3a8sf4m3s73ccobvg_ibm_kingston.json) | `dci3a8sf4m3s73ccobvg` | `ibm_kingston` | 2026-12-17 | `DONE` | `ea9fde8600b45704…` |
| [`live_20261219/dci3a8u3bgfs73dmvivg_ibm_fez.json`](./live_20261219/dci3a8u3bgfs73dmvivg_ibm_fez.json) | `dci3a8u3bgfs73dmvivg` | `ibm_fez` | 2026-12-17 | `DONE` | `2c3a50948f43bcf7…` |
| [`live_20261219/dci3jckf4m3s73ccon80_ibm_kingston.json`](./live_20261219/dci3jckf4m3s73ccon80_ibm_kingston.json) | `dci3jckf4m3s73ccon80` | `ibm_kingston` | 2026-12-17 | `DONE` | `2653b1c8f071c142…` |
| [`live_20261219/dci3jcm3bgfs73dmvtn0_ibm_fez.json`](./live_20261219/dci3jcm3bgfs73dmvtn0_ibm_fez.json) | `dci3jcm3bgfs73dmvtn0` | `ibm_fez` | 2026-12-17 | `DONE` | `8d36a9aeed537dd5…` |

## Verify Checksum Locally

```bash
python3 -c "import json, hashlib, pathlib; m=json.loads(pathlib.Path('MANIFEST_SHA256.json').read_text()); ok=[hashlib.sha256(pathlib.Path(e['relative_path']).read_bytes()).hexdigest()==e['sha256'] for e in m['files']]; print(sum(ok),'/',len(ok),'OK')"
```
