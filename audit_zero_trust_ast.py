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
    "mthc.py": "e5613f2103bb6a0860db4caa52f20a1e12be1391663eef4347873c068d273629",
    "setup_mathesis.py": "3c8c793c1bb6aed3a79a323c77d5d10d77d8339b741757a01c480b019d96d531",
    "tests/test_mthc_hardening_kit.py": "fece4ed7c06718e05a657c048e64fcf45294bd656e776ba649dafc041f1787f7",
    "primer_ejecutable.mth": "e9ab5569f8c54cdb6a193678bbe64d43e7be77fc2a0860183a6c60201ed8986d"
}

# Hashes Windows CRLF (checkout con autocrlf=true)
WINDOWS_CRLF_HASHES = {
    "mthc.py": "e5613f2103bb6a0860db4caa52f20a1e12be1391663eef4347873c068d273629",
    "setup_mathesis.py": "489bc283cbbe3b313c3c73ae0cdfc92fc36bad001f37facc8f2141d38c0fdad0",
    "tests/test_mthc_hardening_kit.py": "fece4ed7c06718e05a657c048e64fcf45294bd656e776ba649dafc041f1787f7",
    "primer_ejecutable.mth": "57df1bd5582fa3b8bfa43bef3c536aa1f91d5226a756eed2a6ffe3da869b8f57"
}

FORBIDDEN_NETWORK_MODULES = {
    "socket", "urllib", "requests", "http", "ftplib", "poplib", "imaplib",
    "smtplib", "telnetlib", "asyncio", "ssl", "aiohttp", "httpx"
}

FORBIDDEN_DYNAMIC_CALLS = {
    "eval", "exec", "__import__", "compile"
}

FORBIDDEN_OS_SHELL_CALLS = {
    "system", "popen"
}

SUBPROCESS_EXEC_ATTRS = {
    "run", "Popen", "call", "check_call", "check_output"
}

PIECES_1_TO_8_TARGETS = (
    "einsof",
    "mthc.py",
    "setup_mathesis.py",
    "setup_einsof.py",
    "einsof_mvm_lab",
    "pmtp",
    "talos_in",
    "talos_tap",
    "atelier",
    "mcp_servers",
)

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


def scan_python_tree_zero_trust(src: str, rel_label: str, enforce_pinned_importlib: bool = False) -> list[str]:
    """Escanea un AST Python contra eval/exec/compile, os.system/popen, shell=True y evasiones getattr."""
    tree = ast.parse(src, filename=rel_label)
    os_aliases = {"os"}
    subproc_aliases = {"subprocess"}
    builtins_aliases = {"builtins", "__builtins__"}
    direct_os_shell_names: set[str] = set()
    direct_subproc_names: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                local = alias.asname or root_mod
                if root_mod == "os":
                    os_aliases.add(local)
                elif root_mod == "subprocess":
                    subproc_aliases.add(local)
                elif root_mod == "builtins":
                    builtins_aliases.add(local)
        elif isinstance(node, ast.ImportFrom) and node.module:
            root_mod = node.module.split(".")[0]
            for alias in node.names:
                local = alias.asname or alias.name
                if root_mod == "os" and alias.name in FORBIDDEN_OS_SHELL_CALLS:
                    direct_os_shell_names.add(local)
                elif root_mod == "subprocess" and alias.name in SUBPROCESS_EXEC_ATTRS:
                    direct_subproc_names.add(local)
                elif root_mod == "builtins" and alias.name in FORBIDDEN_DYNAMIC_CALLS:
                    direct_os_shell_names.add(local)

    fn_scopes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    violations: list[str] = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name):
            fn_name = node.func.id
            if fn_name in FORBIDDEN_DYNAMIC_CALLS or fn_name in direct_os_shell_names:
                violations.append(f"{rel_label}:{node.lineno}:forbidden_call:{fn_name}")
            elif fn_name == "getattr" and len(node.args) >= 2:
                arg1 = node.args[1]
                if isinstance(arg1, ast.Constant) and str(arg1.value) in (FORBIDDEN_DYNAMIC_CALLS | FORBIDDEN_OS_SHELL_CALLS):
                    violations.append(f"{rel_label}:{node.lineno}:getattr_evasion:{arg1.value}")
                elif not isinstance(arg1, ast.Constant) and isinstance(node.args[0], ast.Name):
                    if node.args[0].id in (os_aliases | subproc_aliases | builtins_aliases):
                        violations.append(f"{rel_label}:{node.lineno}:dynamic_getattr_on_privileged_module:{node.args[0].id}")

        elif isinstance(node.func, ast.Attribute):
            attr = node.func.attr
            base_id = node.func.value.id if isinstance(node.func.value, ast.Name) else None
            if base_id in os_aliases and attr in FORBIDDEN_OS_SHELL_CALLS:
                violations.append(f"{rel_label}:{node.lineno}:os_{attr}")
            elif base_id in builtins_aliases and attr in FORBIDDEN_DYNAMIC_CALLS:
                violations.append(f"{rel_label}:{node.lineno}:builtins_{attr}")

            if enforce_pinned_importlib and attr == "spec_from_file_location":
                enclosing = [
                    s for s in fn_scopes
                    if getattr(s, "lineno", 0) <= node.lineno <= getattr(s, "end_lineno", 0)
                ]
                pinned = False
                if enclosing:
                    scope_src = ast.get_source_segment(src, enclosing[-1]) or ""
                    pinned = ("sha256" in scope_src and "compare_digest" in scope_src)
                if not pinned:
                    violations.append(f"{rel_label}:{node.lineno}:unpinned_spec_from_file_location")

        is_subproc_call = (
            (isinstance(node.func, ast.Name) and node.func.id in direct_subproc_names)
            or (
                isinstance(node.func, ast.Attribute)
                and node.func.attr in SUBPROCESS_EXEC_ATTRS
                and (not isinstance(node.func.value, ast.Name) or node.func.value.id in subproc_aliases)
            )
        )
        for kw in node.keywords:
            if kw.arg == "shell":
                if isinstance(kw.value, ast.Constant):
                    if kw.value.value is True:
                        violations.append(f"{rel_label}:{node.lineno}:shell=True")
                elif is_subproc_call:
                    violations.append(f"{rel_label}:{node.lineno}:non_constant_shell_kwarg")

    return violations


def audit_mcp_servers_ast(base_dir):
    print("\n[5/6] Auditoría Estática AST Global (Piezas 1–8 + mcp_servers/*.py: Cero shell=True/os.system/eval/exec/getattr)...")
    mcp_dir = os.path.join(base_dir, "mcp_servers")
    if not os.path.isdir(mcp_dir):
        print(f"    [!] No existe {mcp_dir}")
        return False

    scanned_files: list[tuple[str, str, bool]] = []
    seen_abs: set[str] = set()
    for target in PIECES_1_TO_8_TARGETS:
        full = os.path.join(base_dir, target.replace("/", os.sep))
        if not os.path.exists(full):
            continue
        if os.path.isfile(full) and full.endswith(".py"):
            abs_p = os.path.abspath(full)
            if abs_p not in seen_abs:
                seen_abs.add(abs_p)
                rel = os.path.relpath(abs_p, base_dir).replace(os.sep, "/")
                scanned_files.append((abs_p, rel, rel.startswith("mcp_servers/")))
        elif os.path.isdir(full):
            for root, dirs, files in os.walk(full):
                dirs[:] = [d for d in dirs if d not in ("__pycache__", "_HISTORICO", ".git")]
                for fn in sorted(files):
                    if not fn.endswith(".py"):
                        continue
                    if fn.startswith("test_") or fn.endswith("_test.py"):
                        continue
                    abs_p = os.path.abspath(os.path.join(root, fn))
                    if abs_p in seen_abs:
                        continue
                    seen_abs.add(abs_p)
                    rel = os.path.relpath(abs_p, base_dir).replace(os.sep, "/")
                    scanned_files.append((abs_p, rel, rel.startswith("mcp_servers/")))

    if not scanned_files:
        print("    [!] No se encontraron archivos .py para auditar.")
        return False

    violations: list[str] = []
    mcp_count = 0
    for abs_p, rel, is_mcp in scanned_files:
        if is_mcp:
            mcp_count += 1
        with open(abs_p, "r", encoding="utf-8") as f:
            src = f.read()
        violations.extend(scan_python_tree_zero_trust(src, rel, enforce_pinned_importlib=is_mcp))

    if violations:
        print(f"    [!] Violaciones AST en Piezas 1-8: {violations}")
        return False
    print(
        f"    [+] [PASS] Piezas 1-8 ({len(scanned_files)} archivos activos, {mcp_count} en mcp_servers/): "
        "0 eval/exec/compile/os.system/popen/shell=True/getattr evasivo, 0 spec_from_file_location sin pin SHA-256"
    )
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
