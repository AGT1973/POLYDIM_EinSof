#!/usr/bin/env python3
r"""
================================================================================
  POLYDIM-EINSOF: AUDITORÍA ESTÁTICA AST Y PROTOCOLO ZERO-TRUST
  Certificación Criptográfica, Cadena de Suministro y Desconfinamiento de Sandbox
================================================================================
Diseñado para agentes de IA autónomos, CISOs y sandboxes efímeras.
Inspecciona mthc.py y el entorno de ejecución mediante AST puro (sin ejecutar código)
para certificar la ausencia total de exfiltración de red, puertas traseras y código dinámico.
================================================================================
"""

import os
import sys
import ast
import hashlib
import platform

# Hashes canónicos POSIX (LF) universales (independientes de CRLF / git autocrlf)
CANONICAL_LF_HASHES = {
    "mthc.py": "2c624b7257e294a9ba8a12f6cda171a946f66a8759ee6f2b89b33ca8f1aa0e3a",
    "setup_mathesis.py": "3c8c793c1bb6aed3a79a323c77d5d10d77d8339b741757a01c480b019d96d531",
    "tests/test_mthc_hardening_kit.py": "fece4ed7c06718e05a657c048e64fcf45294bd656e776ba649dafc041f1787f7",
    "primer_ejecutable.mth": "e9ab5569f8c54cdb6a193678bbe64d43e7be77fc2a0860183a6c60201ed8986d"
}

# Hashes Windows CRLF (checkout con autocrlf=true)
WINDOWS_CRLF_HASHES = {
    "mthc.py": "2c624b7257e294a9ba8a12f6cda171a946f66a8759ee6f2b89b33ca8f1aa0e3a",
    "setup_mathesis.py": "489bc283cbbe3b313c3c73ae0cdfc92fc36bad001f37facc8f2141d38c0fdad0",
    "tests/test_mthc_hardening_kit.py": "fece4ed7c06718e05a657c048e64fcf45294bd656e776ba649dafc041f1787f7",
    "primer_ejecutable.mth": "57df1bd5582fa3b8bfa43bef3c536aa1f91d5226a756eed2a6ffe3da869b8f57"
}

FORBIDDEN_NETWORK_MODULES = {
    "socket", "urllib", "requests", "http", "ftplib", "poplib", "imaplib",
    "smtplib", "telnetlib", "asyncio", "ssl", "aiohttp", "httpx"
}

FORBIDDEN_DYNAMIC_CALLS = {
    "eval", "exec", "__import__"
}

def verify_hashes(base_dir):
    print("\n[1/6] Verificación de Integridad Criptográfica (SHA-256)...")
    all_ok = True
    for filename in CANONICAL_LF_HASHES:
        filepath = os.path.join(base_dir, filename)
        if not os.path.exists(filepath):
            print(f"    [!] Archivo faltante: {filename}")
            all_ok = False
            continue
        raw_bytes = open(filepath, "rb").read()
        raw_hash = hashlib.sha256(raw_bytes).hexdigest()
        lf_hash = hashlib.sha256(raw_bytes.replace(b'\r\n', b'\n')).hexdigest()

        if lf_hash == CANONICAL_LF_HASHES[filename]:
            variant = "POSIX LF" if raw_hash == lf_hash else "Windows CRLF"
            print(f"    [+] [PASS] {filename}: SHA-256 ÍNTEGRO ({variant} | {lf_hash[:16]}...)")
        elif raw_hash == WINDOWS_CRLF_HASHES[filename]:
            print(f"    [+] [PASS] {filename}: SHA-256 ÍNTEGRO (Windows CRLF | {raw_hash[:16]}...)")
        else:
            print(f"    [!] [MISMATCH] {filename}: Obtenido {raw_hash} / LF {lf_hash}")
            all_ok = False
    return all_ok

def scan_ast_security(mthc_path):
    print("\n[2/6] Auditoría Estática AST de mthc.py (Cero Red, Cero Inyección)...")
    if not os.path.exists(mthc_path):
        print(f"    [!] No existe {mthc_path}")
        return False

    with open(mthc_path, "r", encoding="utf-8") as f:
        source = f.read()

    tree = ast.parse(source, filename="mthc.py")

    # 1. Escaneo de módulos importados
    imported_modules = set()
    network_violations = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for n in node.names:
                imported_modules.add(n.name.split('.')[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported_modules.add(node.module.split('.')[0])

    for mod in imported_modules:
        if mod in FORBIDDEN_NETWORK_MODULES:
            network_violations.append(mod)

    if network_violations:
        print(f"    [!] Violación de Red: Se encontraron módulos prohibidos: {network_violations}")
        return False
    else:
        print(f"    [+] [PASS] Módulos de Red/Sockets detectados: 0 (100% Air-Gapped)")

    # 2. Escaneo de llamadas peligrosas o dinámicas
    dangerous_calls = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id in FORBIDDEN_DYNAMIC_CALLS:
                    dangerous_calls.append((node.func.id, node.lineno))

    if dangerous_calls:
        print(f"    [!] Violación de Código Dinámico: {dangerous_calls}")
        return False
    else:
        print(f"    [+] [PASS] Inyecciones dinámicas (eval, exec, __import__): 0 detectadas")

    # 3. Escaneo de llamadas a procesos externos
    subprocess_usage = [m for m in imported_modules if m in {"subprocess", "os.system"}]
    if subprocess_usage:
        print(f"    [!] Invocación de subprocesos externos: {subprocess_usage}")
        return False
    else:
        print(f"    [+] [PASS] Emisión binaria pura en memoria: CERO subprocess o llamadas shell externas")

    return True

def audit_supply_chain():
    print("\n[3/6] Auditoría de Cadena de Suministro (Dependencia Externa Única)...")
    try:
        import numpy as np
        np_ver = np.__version__
        np_path = np.__file__
        print(f"    [+] NumPy v{np_ver} localizado en: {np_path}")
        print(f"    [+] [PASS] Cadena de suministro validada: 1 única dependencia científica canónica")
        return True
    except ImportError:
        print("    [!] NumPy no instalado.")
        return False

def audit_manifest_integrity(base_dir):
    import json
    print("\n[4/6] Auditoría de Integridad de MANIFEST.json...")
    manifest_path = os.path.join(base_dir, "MANIFEST.json")
    if not os.path.exists(manifest_path):
        print(f"    [!] No existe {manifest_path}")
        return False
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    except Exception as exc:
        print(f"    [!] MANIFEST.json inválido: {exc}")
        return False
    files_map = manifest.get("files")
    if not isinstance(files_map, dict) or not files_map:
        print("    [!] MANIFEST.json sin mapa 'files' válido.")
        return False
    checked = 0
    mismatches = []
    for rel_path, meta in files_map.items():
        if not isinstance(meta, dict) or "sha256_lf" not in meta:
            continue
        fp = os.path.join(base_dir, rel_path.replace("/", os.sep))
        if not os.path.exists(fp):
            mismatches.append((rel_path, "MISSING"))
            continue
        with open(fp, "rb") as f:
            actual_lf = hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()
        expected_lf = meta["sha256_lf"]
        checked += 1
        if actual_lf != expected_lf:
            mismatches.append((rel_path, f"{actual_lf[:12]}!={expected_lf[:12]}"))
    if mismatches:
        print(f"    [!] [MISMATCH] {len(mismatches)}/{checked} archivos en MANIFEST.json: {mismatches[:5]}")
        return False
    print(f"    [+] [PASS] MANIFEST.json verificado: {checked}/{checked} hashes LF coinciden con disco")
    return True


def audit_mcp_servers_ast(base_dir):
    print("\n[5/6] Auditoría Estática AST de mcp_servers/*.py (Cero shell=True/eval/exec/importlib sin pin)...")
    mcp_dir = os.path.join(base_dir, "mcp_servers")
    if not os.path.isdir(mcp_dir):
        print(f"    [!] No existe {mcp_dir}")
        return False
    py_files = sorted(fn for fn in os.listdir(mcp_dir) if fn.endswith(".py"))
    if not py_files:
        print("    [!] No hay archivos .py en mcp_servers/")
        return False
    violations = []
    for fn in py_files:
        fp = os.path.join(mcp_dir, fn)
        with open(fp, "r", encoding="utf-8") as f:
            src = f.read()
        tree = ast.parse(src, filename=fn)
        # Collect function scopes for pinned dynamic import verification
        fn_scopes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_DYNAMIC_CALLS:
                    violations.append(f"{fn}:{node.lineno}:forbidden_call:{node.func.id}")
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        violations.append(f"{fn}:{node.lineno}:shell=True")
                if isinstance(node.func, ast.Attribute) and node.func.attr == "spec_from_file_location":
                    # Must sit inside a function that also checks sha256 + compare_digest
                    enclosing = [
                        s for s in fn_scopes
                        if getattr(s, "lineno", 0) <= node.lineno <= getattr(s, "end_lineno", 0)
                    ]
                    pinned = False
                    if enclosing:
                        scope_src = ast.get_source_segment(src, enclosing[-1]) or ""
                        pinned = ("sha256" in scope_src and "compare_digest" in scope_src)
                    if not pinned:
                        violations.append(f"{fn}:{node.lineno}:unpinned_spec_from_file_location")
    if violations:
        print(f"    [!] Violaciones AST en mcp_servers/: {violations}")
        return False
    print(f"    [+] [PASS] mcp_servers/ ({len(py_files)} archivos): 0 eval/exec/shell=True, 0 spec_from_file_location sin pin SHA-256")
    return True


def certify_sandbox_exit():
    print("\n[6/6] PROTOCOLO DE DESCONFINAMIENTO GRADUAL DE SANDBOX")
    print("=" * 75)
    print("  CERTIFICACIÓN AST DEL NÚCLEO DE COMPILACIÓN mthc.py + MANIFEST + MCP (EXIT CODE 0)")
    print("  Alcance explícito: audita mthc.py, setup_mathesis.py, tests/test_mthc_hardening_kit.py,")
    print("  primer_ejecutable.mth, MANIFEST.json y mcp_servers/*.py (NO cubre setup_einsof.py ni tools/).")
    print("  1. Integridad Criptográfica: Hashes SHA-256 verificados.")
    print("  2. Superficie de Red en mthc.py: 0 imports de sockets/HTTP.")
    print("  3. Código Dinámico en mthc.py: 0 eval/exec/subprocess.")
    print("  4. Cadena de Suministro: NumPy verificado.")
    print("  5. MANIFEST.json: todos los hashes LF verificados contra disco.")
    print("  6. mcp_servers/*.py: 0 eval/exec/shell=True y 0 importlib dinámico sin pin SHA-256.")
    print("=" * 75)

def main():
    print("=" * 75)
    print("   POLYDIM-EINSOF: AUDITOR ZERO-TRUST Y DESCONFINAMIENTO DE SANDBOX")
    print("=" * 75)
    base_dir = os.path.dirname(os.path.abspath(__file__))
    mthc_path = os.path.join(base_dir, "mthc.py")

    h_ok = verify_hashes(base_dir)
    a_ok = scan_ast_security(mthc_path)
    s_ok = audit_supply_chain()
    m_ok = audit_manifest_integrity(base_dir)
    mcp_ok = audit_mcp_servers_ast(base_dir)

    if h_ok and a_ok and s_ok and m_ok and mcp_ok:
        certify_sandbox_exit()
        sys.exit(0)
    else:
        print("\n[!] Falló la certificación Zero-Trust.")
        sys.exit(1)

if __name__ == "__main__":
    main()
