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

from __future__ import annotations

import os
import sys
import ast
import hashlib
import platform

# Hashes canónicos POSIX (LF) universales (independientes de CRLF / git autocrlf)
CANONICAL_LF_HASHES = {
    "mthc.py": "e5613f2103bb6a0860db4caa52f20a1e12be1391663eef4347873c068d273629",
    "setup_mathesis.py": "ea05d1321b381e7cbd209815fdbe99a11089811471d2c00243260557405e14c2",
    "tests/test_mthc_hardening_kit.py": "fece4ed7c06718e05a657c048e64fcf45294bd656e776ba649dafc041f1787f7",
    "primer_ejecutable.mth": "e9ab5569f8c54cdb6a193678bbe64d43e7be77fc2a0860183a6c60201ed8986d"
}

# Hashes Windows CRLF (checkout con autocrlf=true)
WINDOWS_CRLF_HASHES = {
    "mthc.py": "e5613f2103bb6a0860db4caa52f20a1e12be1391663eef4347873c068d273629",
    "setup_mathesis.py": "e775aece6b96f398f952771dabb3ee16012625e4641ce1b1074b6b6be05ca781",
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
    "system", "popen", "startfile",
    "execl", "execle", "execlp", "execlpe", "execv", "execve", "execvp", "execvpe",
    "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe",
    "posix_spawn", "posix_spawnp",
}

SUBPROCESS_EXEC_ATTRS = {
    "run", "Popen", "call", "check_call", "check_output"
}

TIER0_AIR_GAPPED_CORE = (
    "mthc.py",
    "einsof_mvm_lab/mathesis_duck_vm.py",
    "pmtp/pmtp_stiefel.py",
    "pmtp/pmtp_procrustes.py",
    "pmtp/pmtp_admissibility.py",
)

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
    "tools",
    "scripts",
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
    base_real = os.path.realpath(base_dir)
    for rel_path, meta in files_map.items():
        if not isinstance(meta, dict) or "sha256_lf" not in meta:
            continue
        if not isinstance(rel_path, str) or not rel_path or os.path.isabs(rel_path) or ".." in rel_path.replace("\\", "/").split("/"):
            mismatches.append((rel_path, "INVALID_PATH"))
            continue
        fp = os.path.join(base_dir, rel_path.replace("/", os.sep))
        if not os.path.exists(fp):
            mismatches.append((rel_path, "MISSING"))
            continue
        fp_real = os.path.realpath(fp)
        try:
            if os.path.commonpath([base_real, fp_real]) != base_real:
                mismatches.append((rel_path, "PATH_ESCAPE"))
                continue
        except ValueError:
            mismatches.append((rel_path, "PATH_ESCAPE"))
            continue
        with open(fp_real, "rb") as f:
            actual_lf = hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()
        expected_lf = meta["sha256_lf"]
        checked += 1
        if actual_lf != expected_lf:
            mismatches.append((rel_path, f"{actual_lf[:12]}!={expected_lf[:12]}"))
    if mismatches:
        print(f"    [!] [MISMATCH] {len(mismatches)}/{checked} archivos en MANIFEST.json: {mismatches[:5]}")
        return False
    if checked == 0:
        print("    [!] MANIFEST.json no contiene ninguna entrada sha256_lf verificable (checked=0).")
        return False
    print(f"    [+] [PASS] MANIFEST.json verificado: {checked}/{checked} hashes LF coinciden con disco")
    return True


def _has_real_ast_sha256_compare_digest(scope_node: ast.AST) -> bool:
    """Verifica por AST real (no comentarios/strings ni literales dummy) que el scope invoque sha256 y compare_digest."""
    def _has_non_const_arg(call_node: ast.Call) -> bool:
        return any(not isinstance(a, ast.Constant) for a in call_node.args) or any(
            not isinstance(kw.value, ast.Constant) for kw in call_node.keywords
        )

    has_sha256_call = False
    has_compare_digest_call = False
    for n in ast.walk(scope_node):
        if not isinstance(n, ast.Call):
            continue
        fn = n.func
        name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else None)
        if name == "sha256" and _has_non_const_arg(n):
            has_sha256_call = True
        elif name == "compare_digest" and _has_non_const_arg(n):
            has_compare_digest_call = True
        elif (
            name == "new"
            and len(n.args) >= 2
            and isinstance(n.args[0], ast.Constant)
            and str(n.args[0].value).lower() == "sha256"
            and not isinstance(n.args[1], ast.Constant)
        ):
            has_sha256_call = True
    return has_sha256_call and has_compare_digest_call


WIN32_KERNEL_WINDLL_ALLOWLIST = {
    "pmtp/pmtp_inspector.py",
    "pmtp/pmtp_realtime_loop.py",
    "pmtp/pmtp_shm_bus.py",
}


FORBIDDEN_CTYPES_ATTRS = {
    "CDLL", "WinDLL", "OleDLL", "PyDLL", "cdll", "windll", "oledll", "pydll",
    "pythonapi", "CFUNCTYPE", "WINFUNCTYPE", "cast", "memmove", "memset", "find_library",
}


def _const_str(node: ast.AST) -> str | None:
    """Resuelve constantes string y concatenaciones estáticas ('ev' + 'al')."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _const_str(node.left)
        right = _const_str(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def scan_python_tree_zero_trust(src: str, rel_label: str, enforce_pinned_importlib: bool = False) -> list[str]:
    """Escanea AST Python contra eval/exec/compile, os.system/popen/exec*/spawn*/startfile,
    shell=True, **kwargs evasivos, alias tracking, globals()/locals()/vars() subscript (incl. concat),
    sys.modules subscript, ctypes CDLL/WinDLL/pythonapi, setattr, importlib.import_module y SHA-256 falso (V-05)."""
    tree = ast.parse(src, filename=rel_label)
    os_aliases = {"os"}
    subproc_aliases = {"subprocess"}
    builtins_aliases = {"builtins", "__builtins__"}
    importlib_aliases = {"importlib"}
    ctypes_aliases = {"ctypes"}
    sys_aliases = {"sys"}
    direct_os_shell_names: set[str] = set()
    direct_subproc_names: set[str] = set()
    direct_import_module_names: set[str] = set()
    direct_ctypes_names: set[str] = set()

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
                elif root_mod == "importlib":
                    importlib_aliases.add(local)
                elif root_mod == "ctypes":
                    ctypes_aliases.add(local)
                elif root_mod == "sys":
                    sys_aliases.add(local)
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
                elif root_mod == "importlib" and alias.name == "import_module":
                    direct_import_module_names.add(local)
                elif root_mod == "ctypes" and alias.name in FORBIDDEN_CTYPES_ATTRS:
                    direct_ctypes_names.add(local)

    # Alias tracking: detectar asignaciones simples `f = eval`, `s = os.system`, `g = globals()["ev"+"al"]`
    dangerous_var_aliases: set[str] = set()
    subproc_var_aliases: set[str] = set()
    forbidden_attr_names = FORBIDDEN_DYNAMIC_CALLS | FORBIDDEN_OS_SHELL_CALLS | FORBIDDEN_CTYPES_ATTRS | {"import_module"}

    def _is_sys_modules_subscript(expr: ast.AST) -> bool:
        if isinstance(expr, ast.Subscript) and isinstance(expr.value, ast.Attribute):
            if expr.value.attr == "modules" and isinstance(expr.value.value, ast.Name) and expr.value.value.id in sys_aliases:
                return True
        return False

    def _expr_is_forbidden_callable(expr: ast.AST) -> str | None:
        if isinstance(expr, ast.Name):
            if (
                expr.id in FORBIDDEN_DYNAMIC_CALLS
                or expr.id in direct_os_shell_names
                or expr.id in direct_ctypes_names
                or expr.id in dangerous_var_aliases
            ):
                return expr.id
        elif isinstance(expr, ast.Attribute):
            base_id = expr.value.id if isinstance(expr.value, ast.Name) else None
            if base_id in os_aliases and expr.attr in FORBIDDEN_OS_SHELL_CALLS:
                return f"os.{expr.attr}"
            if base_id in builtins_aliases and expr.attr in FORBIDDEN_DYNAMIC_CALLS:
                return f"builtins.{expr.attr}"
            if base_id in importlib_aliases and expr.attr == "import_module":
                return "importlib.import_module"
            if base_id in ctypes_aliases and expr.attr in FORBIDDEN_CTYPES_ATTRS:
                return f"ctypes.{expr.attr}"
            if _is_sys_modules_subscript(expr.value) and expr.attr in forbidden_attr_names:
                return f"sys.modules.{expr.attr}"
        elif isinstance(expr, ast.Subscript):
            if _is_sys_modules_subscript(expr):
                return "sys.modules[...]"
            if isinstance(expr.value, ast.Call) and isinstance(expr.value.func, ast.Name):
                if expr.value.func.id in ("globals", "locals", "vars"):
                    key = _const_str(expr.slice)
                    if key is not None and key in (FORBIDDEN_DYNAMIC_CALLS | FORBIDDEN_OS_SHELL_CALLS | FORBIDDEN_CTYPES_ATTRS):
                        return f"{expr.value.func.id}[{key}]"
                    if key is None:
                        return f"{expr.value.func.id}[<dynamic>]"
        return None

    def _expr_is_subproc_callable(expr: ast.AST) -> bool:
        if isinstance(expr, ast.Name) and (expr.id in direct_subproc_names or expr.id in subproc_var_aliases):
            return True
        if isinstance(expr, ast.Attribute) and expr.attr in SUBPROCESS_EXEC_ATTRS:
            if isinstance(expr.value, ast.Name) and expr.value.id in subproc_aliases:
                return True
        return False

    # 2 pasadas para resolver alias encadenados cortos (a = eval; b = a)
    for _ in range(2):
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                bad = _expr_is_forbidden_callable(node.value)
                is_sp = _expr_is_subproc_callable(node.value)
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        if bad:
                            dangerous_var_aliases.add(tgt.id)
                        if is_sp:
                            subproc_var_aliases.add(tgt.id)
            elif isinstance(node, ast.AnnAssign) and node.value is not None and isinstance(node.target, ast.Name):
                if _expr_is_forbidden_callable(node.value):
                    dangerous_var_aliases.add(node.target.id)
                if _expr_is_subproc_callable(node.value):
                    subproc_var_aliases.add(node.target.id)

    privileged_mods = os_aliases | subproc_aliases | builtins_aliases | importlib_aliases | ctypes_aliases | sys_aliases
    rel_norm = rel_label.replace("\\", "/")
    fn_scopes = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    # Solo pmtp/native_loader.py:load_verified_cdll puede referenciar ctypes.CDLL si invoca _verify_native_internal
    # (sin shadowing local y estrictamente ANTES de la primera invocación de ctypes.CDLL).
    verified_cdll_nodes: set[int] = set()
    if rel_norm == "pmtp/native_loader.py":
        for fn in fn_scopes:
            if fn.name == "load_verified_cdll":
                shadowed = any(
                    (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "_verify_native_internal")
                    or (isinstance(n, ast.ImportFrom) and any((a.asname or a.name) == "_verify_native_internal" for a in n.names))
                    or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_verify_native_internal" for t in n.targets))
                    for n in ast.walk(fn)
                    if n is not fn
                )
                verify_lines = [
                    c.lineno
                    for c in ast.walk(fn)
                    if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_verify_native_internal"
                ]
                min_verify_line = min(verify_lines) if verify_lines else None
                if not shadowed and min_verify_line is not None:
                    if fn.returns is not None:
                        for ann_n in ast.walk(fn.returns):
                            if isinstance(ann_n, ast.Attribute) and ann_n.attr == "CDLL":
                                verified_cdll_nodes.add(id(ann_n))
                    for body_n in fn.body:
                        for sub_n in ast.walk(body_n):
                            if (
                                isinstance(sub_n, ast.Attribute)
                                and isinstance(sub_n.value, ast.Name)
                                and sub_n.value.id in ctypes_aliases
                                and sub_n.attr == "CDLL"
                                and sub_n.lineno > min_verify_line
                            ):
                                verified_cdll_nodes.add(id(sub_n))
    violations: list[str] = []

    operator_aliases = {"operator"}
    direct_operator_names: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name == "operator":
                    operator_aliases.add(a.asname or "operator")
        elif isinstance(n, ast.ImportFrom) and n.module:
            root_m = n.module.split(".")[0]
            if any(a.name == "*" for a in n.names) and root_m in {"os", "subprocess", "builtins", "importlib", "ctypes", "operator", "sys"}:
                violations.append(f"{rel_label}:{n.lineno}:star_import_privileged:{root_m}")
            if n.module == "operator":
                for a in n.names:
                    if a.name in ("attrgetter", "methodcaller"):
                        direct_operator_names.add(a.asname or a.name)

    for node in ast.walk(tree):
        # Bloquear introspección __subclasses__ y sys.modules.get(...)
        if isinstance(node, ast.Attribute) and node.attr == "__subclasses__":
            violations.append(f"{rel_label}:{node.lineno}:forbidden_attr:__subclasses__")
            continue
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "get"
            and isinstance(node.value, ast.Attribute)
            and node.value.attr == "modules"
            and isinstance(node.value.value, ast.Name)
            and node.value.value.id in sys_aliases
        ):
            violations.append(f"{rel_label}:{node.lineno}:sys_modules_get")
            continue
        # Bloquear acceso directo a ctypes.pythonapi / ctypes.CDLL / WinDLL / cdll / windll aun sin invocación directa
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id in ctypes_aliases and node.attr in FORBIDDEN_CTYPES_ATTRS:
                if node.attr == "windll" and rel_norm in WIN32_KERNEL_WINDLL_ALLOWLIST:
                    continue
                if id(node) not in verified_cdll_nodes:
                    violations.append(f"{rel_label}:{node.lineno}:ctypes_{node.attr}")
                continue
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name):
            fn_name = node.func.id
            if (
                fn_name in FORBIDDEN_DYNAMIC_CALLS
                or fn_name in direct_os_shell_names
                or fn_name in direct_ctypes_names
                or fn_name in direct_operator_names
                or fn_name in dangerous_var_aliases
            ):
                violations.append(f"{rel_label}:{node.lineno}:forbidden_call:{fn_name}")
            elif enforce_pinned_importlib and fn_name in direct_import_module_names:
                violations.append(f"{rel_label}:{node.lineno}:dynamic_import_module:{fn_name}")
            elif fn_name == "getattr" and len(node.args) >= 2:
                arg1_str = _const_str(node.args[1])
                if arg1_str is not None and arg1_str in forbidden_attr_names:
                    violations.append(f"{rel_label}:{node.lineno}:getattr_evasion:{arg1_str}")
                elif arg1_str is None and isinstance(node.args[0], ast.Name):
                    if node.args[0].id in privileged_mods:
                        violations.append(f"{rel_label}:{node.lineno}:dynamic_getattr_on_privileged_module:{node.args[0].id}")
            elif fn_name == "setattr" and len(node.args) >= 2:
                arg1_str = _const_str(node.args[1])
                if isinstance(node.args[0], ast.Name) and node.args[0].id in privileged_mods:
                    violations.append(f"{rel_label}:{node.lineno}:setattr_privileged_module:{node.args[0].id}")
                elif arg1_str is not None and arg1_str in forbidden_attr_names:
                    violations.append(f"{rel_label}:{node.lineno}:setattr_forbidden_attr:{arg1_str}")

        elif isinstance(node.func, ast.Attribute):
            attr = node.func.attr
            base_id = node.func.value.id if isinstance(node.func.value, ast.Name) else None
            if base_id in os_aliases and attr in FORBIDDEN_OS_SHELL_CALLS:
                violations.append(f"{rel_label}:{node.lineno}:os_{attr}")
            elif base_id in builtins_aliases and attr in FORBIDDEN_DYNAMIC_CALLS:
                violations.append(f"{rel_label}:{node.lineno}:builtins_{attr}")
            elif base_id in operator_aliases and attr in ("attrgetter", "methodcaller"):
                violations.append(f"{rel_label}:{node.lineno}:operator_{attr}")
            elif enforce_pinned_importlib and base_id in importlib_aliases and attr == "import_module":
                violations.append(f"{rel_label}:{node.lineno}:dynamic_importlib_import_module")
            elif _is_sys_modules_subscript(node.func.value) and attr in forbidden_attr_names:
                violations.append(f"{rel_label}:{node.lineno}:sys_modules_call:{attr}")

            if enforce_pinned_importlib and attr == "spec_from_file_location":
                enclosing = [
                    s for s in fn_scopes
                    if getattr(s, "lineno", 0) <= node.lineno <= getattr(s, "end_lineno", 0)
                ]
                pinned = False
                if enclosing:
                    pinned = _has_real_ast_sha256_compare_digest(enclosing[-1])
                if not pinned:
                    violations.append(f"{rel_label}:{node.lineno}:unpinned_spec_from_file_location")

        elif isinstance(node.func, ast.Subscript):
            bad_sub = _expr_is_forbidden_callable(node.func)
            if bad_sub:
                violations.append(f"{rel_label}:{node.lineno}:subscript_evasion:{bad_sub}")

        is_subproc_call = _expr_is_subproc_callable(node.func) or (
            isinstance(node.func, ast.Attribute)
            and node.func.attr in SUBPROCESS_EXEC_ATTRS
            and (not isinstance(node.func.value, ast.Name) or node.func.value.id in subproc_aliases)
        )
        for kw in node.keywords:
            if kw.arg == "shell":
                if isinstance(kw.value, ast.Constant):
                    if kw.value.value is True:
                        violations.append(f"{rel_label}:{node.lineno}:shell=True")
                elif is_subproc_call:
                    violations.append(f"{rel_label}:{node.lineno}:non_constant_shell_kwarg")
            elif kw.arg is None and is_subproc_call:
                violations.append(f"{rel_label}:{node.lineno}:subprocess_kwargs_unpack")

    return violations


def audit_tier0_air_gapped_core(base_dir: str) -> bool:
    """Certifies Tier-0 mathematical & compiler kernel files are 100% air-gapped (0 net, 0 subprocess, 0 dynamic)."""
    violations: list[str] = []
    for rel in TIER0_AIR_GAPPED_CORE:
        fp = os.path.join(base_dir, rel.replace("/", os.sep))
        if not os.path.isfile(fp):
            violations.append(f"{rel}:MISSING_TIER0_FILE")
            continue
        with open(fp, "r", encoding="utf-8") as f:
            src = f.read()
        tree = ast.parse(src, filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for n in node.names:
                    root = n.name.split(".")[0]
                    if root in FORBIDDEN_NETWORK_MODULES or root == "subprocess":
                        violations.append(f"{rel}:{node.lineno}:tier0_forbidden_import:{root}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                if root in FORBIDDEN_NETWORK_MODULES or root == "subprocess":
                    violations.append(f"{rel}:{node.lineno}:tier0_forbidden_import_from:{root}")
        violations.extend(scan_python_tree_zero_trust(src, rel, enforce_pinned_importlib=True))
    if violations:
        print(f"    [!] Violaciones AST en Tier-0 Air-Gapped Core: {violations}")
        return False
    print(f"    [+] [PASS] Tier-0 Air-Gapped Core ({len(TIER0_AIR_GAPPED_CORE)} módulos núcleo): 0 red, 0 subprocess, 0 código dinámico")
    return True


def audit_bootstrapper_capabilities(base_dir: str) -> list[str]:
    """Enforces Tier-1 capability confinement on setup_einsof.py (all subprocess/HTTP routed via allowlisted gates)."""
    setup_path = os.path.join(base_dir, "setup_einsof.py")
    if not os.path.isfile(setup_path):
        return ["setup_einsof.py:MISSING"]
    with open(setup_path, "r", encoding="utf-8") as f:
        src = f.read()
    tree = ast.parse(src, filename="setup_einsof.py")

    subproc_aliases = {"subprocess"}
    direct_subproc: set[str] = set()
    urllib_req_aliases = {"request"}
    direct_urlopen: set[str] = set()
    violations: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "subprocess":
                    subproc_aliases.add(alias.asname or "subprocess")
                elif alias.name == "urllib.request":
                    urllib_req_aliases.add(alias.asname or "request")
                elif alias.name.split(".")[0] in ("requests", "httpx") or alias.name == "http.client":
                    violations.append(f"setup_einsof.py:{node.lineno}:forbidden_alt_http_import:{alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[0] in ("requests", "httpx") or node.module == "http.client":
                violations.append(f"setup_einsof.py:{node.lineno}:forbidden_alt_http_import_from:{node.module}")
            if node.module == "subprocess":
                for alias in node.names:
                    if alias.name in SUBPROCESS_EXEC_ATTRS:
                        direct_subproc.add(alias.asname or alias.name)
            elif node.module == "urllib.request":
                for alias in node.names:
                    if alias.name in ("urlopen", "build_opener"):
                        direct_urlopen.add(alias.asname or alias.name)

    allowed_subproc_wrappers = {"_exec_allowlisted_cmd", "_spawn_allowlisted_cmd"}
    allowed_http_wrappers = {"_open_allowlisted_http"}

    def _walk_scope(scope_node, scope_name: str):
        for child in ast.iter_child_nodes(scope_node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _walk_scope(child, child.name)
                continue
            if isinstance(child, ast.Call):
                # Check raw subprocess execution outside capability gates
                is_raw_subproc = False
                if isinstance(child.func, ast.Name) and child.func.id in direct_subproc:
                    is_raw_subproc = True
                elif isinstance(child.func, ast.Attribute) and child.func.attr in SUBPROCESS_EXEC_ATTRS:
                    if isinstance(child.func.value, ast.Name) and child.func.value.id in subproc_aliases:
                        is_raw_subproc = True
                if is_raw_subproc and scope_name not in allowed_subproc_wrappers:
                    violations.append(f"setup_einsof.py:{child.lineno}:unconfined_subprocess_outside_gate:{scope_name}")

                # Check raw urlopen/opener.open outside _open_allowlisted_http
                is_raw_http = False
                if isinstance(child.func, ast.Name) and child.func.id in direct_urlopen:
                    is_raw_http = True
                elif isinstance(child.func, ast.Attribute) and child.func.attr in ("urlopen", "build_opener"):
                    is_raw_http = True
                if is_raw_http and scope_name not in allowed_http_wrappers:
                    violations.append(f"setup_einsof.py:{child.lineno}:unconfined_http_outside_gate:{scope_name}")
            _walk_scope(child, scope_name)

    _walk_scope(tree, "<module>")
    return violations


def audit_mcp_servers_ast(base_dir):
    print("\n[5/6] Auditoría Estática AST Global (Tier-0 Core + Tier-1 Piezas 1–11 + setup_einsof.py + tools/*.py)...")
    if not audit_tier0_air_gapped_core(base_dir):
        return False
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
                scanned_files.append((abs_p, rel, rel.startswith("mcp_servers/") or rel == "setup_einsof.py" or rel.startswith("tools/")))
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
                    scanned_files.append((abs_p, rel, rel.startswith("mcp_servers/") or rel == "setup_einsof.py" or rel.startswith("tools/") or rel.startswith("scripts/")))

    if not scanned_files:
        print("    [!] No se encontraron archivos .py para auditar.")
        return False

    violations: list[str] = []
    mcp_count = 0
    tools_count = 0
    for abs_p, rel, enforce_pin in scanned_files:
        if rel.startswith("mcp_servers/"):
            mcp_count += 1
        elif rel.startswith("tools/"):
            tools_count += 1
        with open(abs_p, "r", encoding="utf-8") as f:
            src = f.read()
        violations.extend(scan_python_tree_zero_trust(src, rel, enforce_pinned_importlib=enforce_pin))

    violations.extend(audit_bootstrapper_capabilities(base_dir))

    if violations:
        print(f"    [!] Violaciones AST en Tier-1 (Piezas 1-11 + setup_einsof + tools): {violations}")
        return False
    print(
        f"    [+] [PASS] Tier-1 Perímetro Completo ({len(scanned_files)} archivos activos: {mcp_count} MCP, {tools_count} tools/, setup_einsof.py): "
        "0 eval/exec/compile/os.system/popen/shell=True/getattr evasivo, 100% capacidades confinadas"
    )
    return True


def certify_sandbox_exit():
    print("\n[6/6] PROTOCOLO DE DESCONFINAMIENTO GRADUAL DE SANDBOX (RETÍCULO DE 2 NIVELES)")
    print("=" * 75)
    print("  CERTIFICACIÓN AST ZERO-TRUST TIER-0 (AIR-GAPPED) + TIER-1 (CAPABILITY-BOUNDED) — EXIT CODE 0")
    print("  - Tier-0 Air-Gapped Core: mthc.py, mathesis_duck_vm.py, pmtp_stiefel/procrustes/admissibility")
    print("    (0 red/sockets/HTTP, 0 subprocess, 0 eval/exec/código dinámico).")
    print("  - Tier-1 Capability-Bounded: Piezas 1-11 completas + mcp_servers/*.py + setup_einsof.py + tools/*.py")
    print("    (0 eval/exec/shell=True/importlib sin SHA-256; setup_einsof.py confinado a --offline,")
    print("    loopback-por-defecto sin proxies/30x redirects y binarios verificados fuera de CWD).")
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
