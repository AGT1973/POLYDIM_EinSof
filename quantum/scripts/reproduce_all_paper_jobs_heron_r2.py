# -*- coding: utf-8 -*-
"""
Consolidated Heron r2 (ibm_fez + ibm_kingston) Paper Reproducibility Runner.
Executes ONE batched SamplerV2 job per live backend covering:
  1. 01_mermin_n5_phase_aligned (16 pubs, 4000 shots)  [replaces dbmcj2l8mdtc73d7nuqg]
  2. 02_mermin_n3_ghz (4 pubs, 4000 shots)              [replaces dead ibm_marrakesh dbm99558ft8s738ueesg]
  3. 03_ghz_scaling N=[3,5,8,12,16,20] (12 pubs, 4000)  [replaces dead ibm_marrakesh dbm9glpkbkrc73cp3igg]
  4. intra_qpu_einsof_turing (2 pubs, 2048 shots)       [replaces dbkiat1kdqps7392h4tg]
  5. gram_4x4 from archived dc48c3i QASM3 (10 pubs, 2048 shots)
  6. toffoli_xz from archived dc50a1q QASM3 (2 pubs, 4096 shots)

Total: 46 pubs per backend, ~150k shots, ONE job per backend (Rule 18 & Rule 19.1).
Saves full immutable archive (QASM3 + metrics + raw counts + derived metrics + SHA-256).
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import math
import pathlib
import sys
import numpy as np

from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister, qasm3
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService, SamplerV2

sys.stdout.reconfigure(line_buffering=True)

ARCHIVE_DIR = pathlib.Path(r"E:\POLYDIM_EINSOF\quantum\data\ibm_immutable_archive")
SCRIPTS_DIR = pathlib.Path(r"E:\POLYDIM_EINSOF\quantum\scripts")
BENCH_DIR = pathlib.Path(r"E:\POLYDIM_EINSOF\benchmarks")


def load_module(path: pathlib.Path, name: str):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def strip_physical_layout(qc: QuantumCircuit) -> QuantumCircuit:
    """Rebuild a logical QuantumCircuit with sequential qubits from an ISA QASM3 circuit."""
    used = sorted({qc.find_bit(q).index for ci in qc.data for q in ci.qubits})
    qmap = {old_i: new_i for new_i, old_i in enumerate(used)}
    n_q = len(used)
    n_c = qc.num_clbits
    out = QuantumCircuit(n_q, n_c, name=qc.name)
    for ci in qc.data:
        qs = [out.qubits[qmap[qc.find_bit(q).index]] for q in ci.qubits]
        cs = [out.clbits[qc.find_bit(c).index] for c in ci.clbits]
        out.append(ci.operation, qs, cs)
    return out


def build_all_logical_circuits():
    """Returns list of dicts: {experiment, label, shots, meta, qc}."""
    items = []

    # 1. Mermin N=5 phase aligned (16 circuits)
    m5 = load_module(SCRIPTS_DIR / "01_mermin_n5_phase_aligned_ibm.py", "m5_mod")
    for idx, (bases, sign) in enumerate(m5.generate_mermin_5q_bases()):
        qc = m5.build_circuit(bases, apply_phase_s=True)
        items.append({
            "experiment": "mermin_n5_phase_aligned",
            "label": "".join(bases),
            "shots": 4000,
            "meta": {"bases": list(bases), "sign": int(sign), "idx": idx},
            "qc": qc,
        })

    # 2. Mermin N=3 GHZ (4 circuits)
    m3 = load_module(SCRIPTS_DIR / "02_mermin_n3_ghz_ibm.py", "m3_mod")
    for bases, sign in [(["X", "X", "X"], 1), (["X", "Y", "Y"], -1), (["Y", "X", "Y"], -1), (["Y", "Y", "X"], -1)]:
        qc = m3.create_ghz_and_measure(3, bases)
        items.append({
            "experiment": "mermin_n3_ghz",
            "label": "".join(bases),
            "shots": 4000,
            "meta": {"bases": list(bases), "sign": int(sign)},
            "qc": qc,
        })

    # 3. GHZ Scaling (12 circuits: N=3,5,8,12,16,20 x Z/X)
    gs = load_module(SCRIPTS_DIR / "03_ghz_scaling_decoherence_ibm.py", "gs_mod")
    for n in [3, 5, 8, 12, 16, 20]:
        items.append({
            "experiment": "ghz_scaling",
            "label": f"GHZ_{n}_Z",
            "shots": 4000,
            "meta": {"n_qubits": n, "basis": "Z"},
            "qc": gs.create_ghz_z_measure(n),
        })
        items.append({
            "experiment": "ghz_scaling",
            "label": f"GHZ_{n}_X",
            "shots": 4000,
            "meta": {"n_qubits": n, "basis": "X"},
            "qc": gs.create_ghz_x_measure(n),
        })

    # 4. Intra-QPU Einsof Turing (2 circuits)
    iq = load_module(BENCH_DIR / "run_intra_qpu_einsof_turing_ibm.py", "iq_mod")
    items.append({
        "experiment": "intra_qpu_einsof_turing",
        "label": "single_3q",
        "shots": 2048,
        "meta": {"copies": 1},
        "qc": iq.build_intra_qpu_einsof_turing_circuit(),
    })
    items.append({
        "experiment": "intra_qpu_einsof_turing",
        "label": "parallel_5x3q",
        "shots": 2048,
        "meta": {"copies": 5},
        "qc": iq.build_multi_turing_parallel_intra_qpu(5),
    })

    # 5. Gram 4x4 (10 exact circuits from archived dc48c3inj2vs73djlu60)
    d_gram = json.loads((ARCHIVE_DIR / "dc48c3inj2vs73djlu60_ibm_fez.json").read_text(encoding="utf-8"))
    for pb in d_gram["pubs"]:
        qc_isa = qasm3.loads(pb["qasm3"])
        qc_log = strip_physical_layout(qc_isa)
        items.append({
            "experiment": "gram_4x4_dc48c3i_repro",
            "label": f"gram_pub_{pb['pub_index']}",
            "shots": 2048,
            "meta": {"source_job": "dc48c3inj2vs73djlu60", "source_pub_index": pb["pub_index"]},
            "qc": qc_log,
        })

    # 6. Toffoli X/Z (2 exact circuits from archived dc50a1qnj2vs73dkr13g)
    d_tof = json.loads((ARCHIVE_DIR / "dc50a1qnj2vs73dkr13g_ibm_fez.json").read_text(encoding="utf-8"))
    for pb in d_tof["pubs"]:
        qc_isa = qasm3.loads(pb["qasm3"])
        qc_log = strip_physical_layout(qc_isa)
        basis = "X" if pb["pub_index"] == 0 else "Z"
        items.append({
            "experiment": "toffoli_xz_dc50a1q_repro",
            "label": f"toffoli_{basis}_pub_{pb['pub_index']}",
            "shots": 4096,
            "meta": {"source_job": "dc50a1qnj2vs73dkr13g", "source_pub_index": pb["pub_index"], "basis": basis},
            "qc": qc_log,
        })

    return items


def parity_expectation(counts: dict) -> float:
    total = sum(counts.values())
    if total == 0:
        return 0.0
    exp = 0.0
    for bs, c in counts.items():
        s = bs.replace(" ", "")
        exp += ((-1) ** (s.count("1") % 2)) * c
    return exp / total


def extract_counts(pub_result) -> dict:
    # Merge all classical registers safely (BitArray.get_counts)
    data = pub_result.data
    reg_names = list(data.keys())
    if len(reg_names) == 1:
        return dict(data[reg_names[0]].get_counts())
    return {k: dict(data[k].get_counts()) for k in reg_names}


def compute_derived_metrics(items, raw_counts_list):
    derived = {}

    # Mermin N=5
    m5_terms = []
    m5_val = 0.0
    for it, cnt in zip(items, raw_counts_list):
        if it["experiment"] == "mermin_n5_phase_aligned":
            c_val = parity_expectation(cnt)
            s = it["meta"]["sign"]
            m5_val += s * c_val
            m5_terms.append({"label": it["label"], "sign": s, "correlator": round(c_val, 6)})
    derived["mermin_n5_phase_aligned"] = {
        "M5_observed": round(m5_val, 6),
        "M5_classical_bound": 4.0,
        "M5_ideal_quantum": 16.0,
        "violates_local_realism": bool(abs(m5_val) > 4.0),
        "terms": m5_terms,
    }

    # Mermin N=3
    m3_terms = []
    m3_val = 0.0
    for it, cnt in zip(items, raw_counts_list):
        if it["experiment"] == "mermin_n3_ghz":
            c_val = parity_expectation(cnt)
            s = it["meta"]["sign"]
            m3_val += s * c_val
            m3_terms.append({"label": it["label"], "sign": s, "correlator": round(c_val, 6)})
    derived["mermin_n3_ghz"] = {
        "M3_observed": round(m3_val, 6),
        "M3_classical_bound": 2.0,
        "M3_ideal_quantum": 4.0,
        "violates_local_realism": bool(abs(m3_val) > 2.0),
        "terms": m3_terms,
    }

    # GHZ Scaling
    ghz_by_n = {}
    for it, cnt in zip(items, raw_counts_list):
        if it["experiment"] == "ghz_scaling":
            n = str(it["meta"]["n_qubits"])
            b = it["meta"]["basis"]
            ghz_by_n.setdefault(n, {})
            total = sum(cnt.values())
            if b == "Z":
                p0 = cnt.get("0" * int(n), 0) / total
                p1 = cnt.get("1" * int(n), 0) / total
                ghz_by_n[n]["z_diag_fidelity"] = round(p0 + p1, 6)
                ghz_by_n[n]["p_all0"] = round(p0, 6)
                ghz_by_n[n]["p_all1"] = round(p1, 6)
            else:
                ghz_by_n[n]["x_parity_expectation"] = round(parity_expectation(cnt), 6)
    for n, d in ghz_by_n.items():
        if "z_diag_fidelity" in d and "x_parity_expectation" in d:
            d["ghz_fidelity_lower_bound"] = round(0.5 * (d["z_diag_fidelity"] + d["x_parity_expectation"]), 6)
    derived["ghz_scaling"] = ghz_by_n

    # Intra-QPU Turing
    iq_out = {}
    for it, cnt in zip(items, raw_counts_list):
        if it["experiment"] == "intra_qpu_einsof_turing":
            if isinstance(cnt, dict) and all(isinstance(v, int) for v in cnt.values()):
                total = sum(cnt.values())
                if it["label"] == "single_3q":
                    p_coh = (cnt.get("000", 0) + cnt.get("111", 0)) / total
                    iq_out["single_3q"] = {"total_shots": total, "coherent_purity_000_111": round(p_coh, 6), "top_counts": dict(sorted(cnt.items(), key=lambda x: -x[1])[:8])}
                else:
                    iq_out["parallel_5x3q"] = {"total_shots": total, "unique_bitstrings": len(cnt), "p_all0": round(cnt.get("0" * 15, 0) / total, 6)}
    derived["intra_qpu_einsof_turing"] = iq_out

    # Gram 4x4 raw probabilities of |0000>
    gram_p0 = {}
    for it, cnt in zip(items, raw_counts_list):
        if it["experiment"] == "gram_4x4_dc48c3i_repro":
            total = sum(cnt.values())
            gram_p0[it["label"]] = {"p_0000": round(cnt.get("0000", 0) / total, 6), "total_shots": total}
    derived["gram_4x4_dc48c3i_repro"] = gram_p0

    # Toffoli X/Z
    tof_out = {}
    for it, cnt in zip(items, raw_counts_list):
        if it["experiment"] == "toffoli_xz_dc50a1q_repro":
            total = sum(cnt.values())
            tof_out[it["meta"]["basis"]] = {
                "total_shots": total,
                "p_000": round(cnt.get("000", 0) / total, 6),
                "counts": cnt,
            }
    derived["toffoli_xz_dc50a1q_repro"] = tof_out

    return derived


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--backends", nargs="+", default=["ibm_fez", "ibm_kingston"])
    args = ap.parse_args()

    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    items = build_all_logical_circuits()
    print(f"Built {len(items)} logical circuits:")
    exp_counts = {}
    for it in items:
        exp_counts[it["experiment"]] = exp_counts.get(it["experiment"], 0) + 1
    for k, v in exp_counts.items():
        print(f"  - {k}: {v} circuits")
    total_shots = sum(it["shots"] for it in items)
    print(f"Total shots per backend: {total_shots}")

    service = QiskitRuntimeService()
    print("Usage before:", json.dumps(service.usage()))

    transpiled_by_bk = {}
    for bname in args.backends:
        backend = service.backend(bname)
        st = backend.status()
        print(f"\n[{bname}] operational={st.operational} pending={st.pending_jobs} nq={backend.num_qubits}")
        if not st.operational:
            raise RuntimeError(f"Backend {bname} is not operational!")
        pm = generate_preset_pass_manager(optimization_level=3, backend=backend)
        tcs = pm.run([it["qc"] for it in items])
        max_d = max(tc.depth() for tc in tcs)
        print(f"  Transpiled {len(tcs)} circuits cleanly! max_depth={max_d}")
        transpiled_by_bk[bname] = (backend, tcs)

    if args.dry_run:
        print("\nDRY RUN OK — zero QPU jobs submitted.")
        return

    # Submit ONE batched job per backend concurrently so both Heron r2 run in parallel
    submitted = []
    for bname, (backend, tcs) in transpiled_by_bk.items():
        pubs = [(tc, None, it["shots"]) for tc, it in zip(tcs, items)]
        sampler = SamplerV2(mode=backend)
        job = sampler.run(pubs)
        jid = job.job_id()
        print(f"\nSUBMITTED {bname} -> job_id={jid} (status={job.status()})")
        submitted.append((bname, jid, job, tcs))

    # Wait for all jobs and write immutable archives
    summary_records = []
    for bname, jid, job, tcs in submitted:
        print(f"\nWaiting for {bname} job {jid} ...")
        res = job.result()
        metrics = job.metrics()
        raw_counts = [extract_counts(r) for r in res]
        derived = compute_derived_metrics(items, raw_counts)

        pubs_payload = []
        for idx, (it, tc, cnt) in enumerate(zip(items, tcs, raw_counts)):
            pubs_payload.append({
                "pub_index": idx,
                "experiment": it["experiment"],
                "label": it["label"],
                "shots": it["shots"],
                "meta": it["meta"],
                "logical_num_qubits": it["qc"].num_qubits,
                "isa_depth": tc.depth(),
                "isa_count_ops": dict(tc.count_ops()),
                "qasm3_isa": qasm3.dumps(tc),
                "counts": cnt,
            })

        payload = {
            "schema": "polydim_ibm_immutable_archive_v2",
            "job_id": jid,
            "backend": bname,
            "primitive_id": "sampler",
            "status": str(job.status()),
            "creation_date": str(job.creation_date),
            "archived_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "ibm_console_url_private": f"https://quantum.cloud.ibm.com/workloads?search={jid}",
            "metrics": metrics,
            "total_pubs": len(pubs_payload),
            "total_shots": total_shots,
            "derived_metrics": derived,
            "pubs": pubs_payload,
        }
        canonical_bytes = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        sha = hashlib.sha256(canonical_bytes).hexdigest()
        payload["sha256_before_hash_field"] = sha

        out_path = ARCHIVE_DIR / f"heron_r2_20261218_{bname}_{jid}.json"
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        file_sha = hashlib.sha256(out_path.read_bytes()).hexdigest()
        print(f"ARCHIVED {out_path} ({out_path.stat().st_size} B) sha256={file_sha}")
        print(f"  M5={derived['mermin_n5_phase_aligned']['M5_observed']} | M3={derived['mermin_n3_ghz']['M3_observed']} | Toffoli_X_p000={derived['toffoli_xz_dc50a1q_repro']['X']['p_000']} | Toffoli_Z_p000={derived['toffoli_xz_dc50a1q_repro']['Z']['p_000']}")
        summary_records.append({
            "backend": bname,
            "job_id": jid,
            "archive_file": out_path.name,
            "file_sha256": file_sha,
            "payload_sha256": sha,
            "derived_headline": {
                "M5": derived["mermin_n5_phase_aligned"]["M5_observed"],
                "M3": derived["mermin_n3_ghz"]["M3_observed"],
                "intra_qpu_purity": derived["intra_qpu_einsof_turing"].get("single_3q", {}).get("coherent_purity_000_111"),
                "toffoli_X_p000": derived["toffoli_xz_dc50a1q_repro"]["X"]["p_000"],
                "toffoli_Z_p000": derived["toffoli_xz_dc50a1q_repro"]["Z"]["p_000"],
            },
        })

    print("\nUsage after:", json.dumps(service.usage()))
    print("SUMMARY:", json.dumps(summary_records, indent=2))


if __name__ == "__main__":
    main()
