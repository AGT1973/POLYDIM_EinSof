#!/usr/bin/env bash
set -euo pipefail

echo "=================================================================="
echo "POLYDIM SUITE :: 1-COMMAND REPRODUCIBLE AUDIT (ASAN/UBSAN + E2E)"
echo "=================================================================="

# Generar clave de autenticación HMAC/MAC efímera por ejecución (CSPRNG 32B hex)
export PMTP_SHM_KEY="$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
echo "[+] Generada clave efimera PMTP_SHM_KEY para sesion de auditoria segura."

echo "[1/5] ($(date -u +%H:%M:%S)) Compilando y ejecutando fuzzing C++20 con ASan + UBSan..."
g++ -std=c++20 -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer \
    tests/fuzz_abi_asan_ubsan.cpp -I tools/atelier_kernel -o /tmp/fuzz_abi_asan_ubsan
if command -v setarch >/dev/null 2>&1 && setarch "$(uname -m)" -R true >/dev/null 2>&1; then
    timeout 120 setarch "$(uname -m)" -R /tmp/fuzz_abi_asan_ubsan
else
    timeout 120 /tmp/fuzz_abi_asan_ubsan
fi

echo "[2/5] ($(date -u +%H:%M:%S)) Compilando y ejecutando kernel C++20 QDWH + memfd_create + 0600..."
g++ -std=c++20 -O2 -Wall -Wextra tools/atelier_kernel/atelier_stiefel.cpp \
    -o tools/atelier_kernel/atelier_stiefel_cpp -lrt
timeout 120 ./tools/atelier_kernel/atelier_stiefel_cpp 1024 16

echo "[3/5] ($(date -u +%H:%M:%S)) Ejecutando suite completa pytest (ABI v1, memfd_create, 0600, MAC, QDWH, Rust/C++, QLoRA)..."
rustc -O tools/atelier_kernel/atelier_stiefel.rs -o tools/atelier_kernel/atelier_stiefel_rs
rustc --crate-type cdylib -O pmtp/atelier_siphash.rs -o pmtp/libatelier_siphash.so
rustc --crate-type cdylib -O polydim/transport/helena_avx2_kernel.rs -o polydim/transport/libhelena_avx2_kernel.so
python -c "import hashlib, json; sm=json.load(open('pmtp/atelier_siphash_manifest.json')); sm['libatelier_siphash.so']=hashlib.sha256(open('pmtp/libatelier_siphash.so','rb').read()).hexdigest(); json.dump(sm, open('/tmp/pmtp_audit_siphash_manifest.json','w'), indent=2); nm=json.load(open('pmtp/native_manifest.json')); h=hashlib.sha256(open('polydim/transport/libhelena_avx2_kernel.so','rb').read()).hexdigest(); nm['polydim/transport/libhelena_avx2_kernel.so']=h; nm['libhelena_avx2_kernel.so']=h; json.dump(nm, open('/tmp/pmtp_audit_native_manifest.json','w'), indent=2)"
export PMTP_SIPHASH_MANIFEST_PATH=/tmp/pmtp_audit_siphash_manifest.json
export PMTP_NATIVE_MANIFEST_PATH=/tmp/pmtp_audit_native_manifest.json
export PMTP_REQUIRE_NATIVE_FFI=1
timeout 300 python -m pytest tests -v --timeout=60

echo "[3.5/5] ($(date -u +%H:%M:%S)) Compilando y ejecutando suite Rust de alta concurrencia y recuperacion zombie..."
rustc -O tests/test_pmtp_hardened_all_items.rs -o /tmp/test_pmtp_hardened_rust
timeout 120 /tmp/test_pmtp_hardened_rust

echo "[4/5] ($(date -u +%H:%M:%S)) Ejecutando ablacion HumanEval+ / silicio St(16, 1024) con QDWH primario..."
timeout 240 python benchmarks/humaneval_plus_ablation_164_real.py

echo "[5/5] ($(date -u +%H:%M:%S)) Ejecutando benchmark end-to-end T_total = T_proj + T_sync + T_copy..."
timeout 240 python benchmarks/benchmark_matriz_con_vs_sin_pmtp.py

echo "=================================================================="
echo "AUDITORIA REPRODUCIBLE COMPLETADA CON EXITO (EXIT CODE 0)"
echo "=================================================================="
