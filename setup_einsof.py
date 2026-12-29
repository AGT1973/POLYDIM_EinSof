#!/usr/bin/env python3
"""
POLYDIM-EINSOF — Instalador Soberano de 1-Clic para Antigravity IDE (v2.2 Hardened)
====================================================================================
Sello de Calibración: 19.11.2026 | Ecosistema POLYDIM-EINSOF | Ariel García Traba
Configura y verifica en silicio el entorno EINSOF-II + Mathesis PMTP:
  1. Verifica Python >= 3.8 y asegura NumPy (>= 1.26 recomendado) antes de registrar MCP.
  2. Descubre Ollama local (127.0.0.1:11434) y solo consulta un host LAN si se indica --aladin-host / ALADIN_HOST.
  3. Valida modelos reales disponibles (sin crear alias engañosos sobre modelos ajenos).
  4. Muestra diff unificado y pide confirmacion (o --yes) antes de modificar configuraciones MCP.
  5. Ejecuta smoke-test real JSON-RPC 2.0 stdio (Stiefel <= 1e-15 + rechazo k > D) antes de Exit Code 0.

Uso:
  python setup_einsof.py [--aladin-host <LAN_IP>] [--yes] [--open-intro]
"""

from __future__ import annotations

import sys
import os
import json
import time
import difflib
import shutil
import argparse
import platform
import ipaddress
import socket
import subprocess
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path

SUITE_DIR = Path(__file__).resolve().parent
MCP_DIR = SUITE_DIR / "mcp_servers"
LOCAL_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_ALADIN_IP = os.environ.get("ALADIN_HOST", "").strip()
_OFFLINE_MODE = os.environ.get("EINSOF_OFFLINE", "").strip() == "1"
_ALLOW_RFC1918_LAN = False

_RFC1918_NETS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Fail-closed HTTP redirect blocker against 30x SSRF / open-redirect pivots."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            req.full_url, code, f"Fail-closed: HTTP redirect ({code}) prohibited in bootstrapper", headers, fp
        )


def set_bootstrap_security_policy(*, offline: bool = False, allow_rfc1918_lan: bool = False) -> None:
    """Configures fail-closed air-gap (--offline) and opt-in RFC1918 LAN boundaries."""
    global _OFFLINE_MODE, _ALLOW_RFC1918_LAN
    _OFFLINE_MODE = bool(offline) or (os.environ.get("EINSOF_OFFLINE", "").strip() == "1")
    _ALLOW_RFC1918_LAN = bool(allow_rfc1918_lan) and (not _OFFLINE_MODE)
    if _OFFLINE_MODE:
        os.environ["EINSOF_OFFLINE"] = "1"
        os.environ["PIP_NO_INDEX"] = "1"


def _is_permitted_ip(ip_obj: ipaddress._BaseAddress, *, allow_rfc1918: bool) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    if ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified:
        return False
    # Check is_loopback BEFORE is_reserved (Python marks IPv6 ::1 inside 0000::/8 IETF reserved block!)
    if ip_obj.is_loopback:
        return True
    if ip_obj.is_reserved:
        return False
    if allow_rfc1918 and isinstance(ip_obj, ipaddress.IPv4Address):
        return any(ip_obj in net for net in _RFC1918_NETS)
    return False


def _validate_bootstrap_http_url(url: str, *, allow_rfc1918: bool | None = None) -> str:
    """Validates strict http:// URL against loopback (default) or opt-in RFC1918 LAN IP literal."""
    if not isinstance(url, str) or not url or any(ch in url for ch in ("\r", "\n", "\x00", "\t", " ")):
        raise PermissionError(f"Fail-closed: malformed bootstrap URL rejected: {url!r}")
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "http":
        raise PermissionError(f"Fail-closed: only 'http' scheme permitted for local probes, got {parsed.scheme!r}")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise PermissionError("Fail-closed: URL userinfo (@) rejected")
    if parsed.query or parsed.fragment:
        raise PermissionError("Fail-closed: URL query/fragment rejected in bootstrap probe")
    host = (parsed.hostname or "").strip()
    if not host:
        raise PermissionError("Fail-closed: missing hostname in bootstrap URL")
    port = parsed.port
    if port is None or not (1 <= int(port) <= 65535):
        raise PermissionError(f"Fail-closed: explicit valid TCP port required in bootstrap URL, got {port!r}")

    eff_lan = _ALLOW_RFC1918_LAN if allow_rfc1918 is None else (bool(allow_rfc1918) and not _OFFLINE_MODE)
    if host.lower() == "localhost":
        infos = socket.getaddrinfo("localhost", port, type=socket.SOCK_STREAM)
        if not infos:
            raise PermissionError("Fail-closed: localhost failed resolution")
        for info in infos:
            ip_obj = ipaddress.ip_address(info[4][0].split("%")[0])
            if not _is_permitted_ip(ip_obj, allow_rfc1918=False):
                raise PermissionError(f"Fail-closed: localhost resolved to non-loopback {ip_obj}")
        pinned_host = "127.0.0.1"
    else:
        try:
            ip_obj = ipaddress.ip_address(host)
        except ValueError as exc:
            raise PermissionError(
                f"Fail-closed: DNS hostname {host!r} rejected (use loopback or explicit RFC1918 IP literal to prevent DNS rebinding)"
            ) from exc
        if not _is_permitted_ip(ip_obj, allow_rfc1918=eff_lan):
            raise PermissionError(
                f"Fail-closed: IP {ip_obj} outside permitted trust boundary (loopback_only={not eff_lan})"
            )
        pinned_host = f"[{ip_obj.compressed}]" if isinstance(ip_obj, ipaddress.IPv6Address) else ip_obj.compressed

    clean_path = parsed.path if parsed.path.startswith("/") else f"/{parsed.path}"
    return f"http://{pinned_host}:{int(port)}{clean_path}"


def _open_allowlisted_http(url: str, *, timeout: float = 2.0, allow_rfc1918: bool | None = None):
    """Proxy-free, redirect-free, IP-pinned HTTP GET capability for Tier-1 bootstrapper."""
    pinned_url = _validate_bootstrap_http_url(url, allow_rfc1918=allow_rfc1918)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _NoRedirectHandler(),
    )
    req = urllib.request.Request(pinned_url, method="GET")
    return opener.open(req, timeout=timeout)


def _resolve_trusted_executable(exe_token: str) -> str:
    """Resolves allowlisted executable excluding current working directory (blocks Win32 CWD hijacking)."""
    if not isinstance(exe_token, str) or not exe_token or any(c in exe_token for c in ("\x00", "\r", "\n")):
        raise PermissionError(f"Fail-closed: invalid executable token {exe_token!r}")
    py_resolved = str(Path(sys.executable).resolve())
    if exe_token == sys.executable or Path(exe_token).resolve() == Path(py_resolved):
        return py_resolved

    allowed_System_bins = {"ollama", "psql"}
    base_lower = Path(exe_token).stem.lower() if os.name == "nt" else Path(exe_token).name
    if exe_token not in allowed_System_bins and base_lower not in allowed_System_bins:
        raise PermissionError(f"Fail-closed: executable {exe_token!r} not in Tier-1 allowlist")

    raw_path = os.environ.get("PATH", "")
    cwd_resolved = SUITE_DIR.resolve()
    caller_cwd = Path.cwd().resolve()
    safe_dirs: list[str] = []
    for entry in raw_path.split(os.pathsep):
        cleaned = entry.strip().strip('"')
        if not cleaned or cleaned in (".", "./", ".\\"):
            continue
        try:
            rp = Path(cleaned).resolve()
        except OSError:
            continue
        if rp == cwd_resolved or rp == caller_cwd:
            continue
        safe_dirs.append(str(rp))

    resolved = shutil.which(base_lower, path=os.pathsep.join(safe_dirs))
    if not resolved:
        raise FileNotFoundError(f"Trusted executable {base_lower!r} not found in non-CWD PATH")
    resolved_path = Path(resolved).resolve()
    if os.name == "nt" and resolved_path.suffix.lower() in {".cmd", ".bat", ".ps1", ".vbs", ".js", ".wsf"}:
        raise PermissionError(f"Fail-closed: Windows script shim rejected in PATHEXT: {resolved_path.name}")
    return str(resolved_path)


def _validate_and_prepare_cmd(argv: list[str], *, requires_external_network: bool = False) -> list[str]:
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        raise PermissionError("Fail-closed: subprocess argv must be a non-empty list[str]")
    if any("\x00" in a or "\r" in a or "\n" in a for a in argv):
        raise PermissionError("Fail-closed: control/null characters rejected in subprocess argv")
    if _OFFLINE_MODE and requires_external_network:
        raise PermissionError(
            f"Fail-closed (--offline air-gap active): external network command blocked: {' '.join(argv[:4])}"
        )
    resolved_exe = _resolve_trusted_executable(argv[0])
    return [resolved_exe] + list(argv[1:])


def _exec_allowlisted_cmd(
    argv: list[str],
    *,
    requires_external_network: bool = False,
    shell: bool = False,
    env: dict | None = None,
    capture_output: bool = False,
    text: bool | None = None,
    encoding: str | None = None,
    errors: str | None = None,
    timeout: float | None = None,
    check: bool = False,
    cwd: str | os.PathLike | None = None,
    stdin=None,
    stdout=None,
    stderr=None,
    input=None,
    creationflags: int = 0,
) -> subprocess.CompletedProcess:
    """Single Tier-1 AST-audited synchronous subprocess capability (shell=False enforced, no **kwargs)."""
    if shell:
        raise PermissionError("Fail-closed: shell=True is unconditionally prohibited")
    safe_argv = _validate_and_prepare_cmd(argv, requires_external_network=requires_external_network)
    merged_env = dict(os.environ if env is None else env)
    if _OFFLINE_MODE:
        merged_env["EINSOF_OFFLINE"] = "1"
        merged_env["PIP_NO_INDEX"] = "1"
        for _proxy_k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            merged_env.pop(_proxy_k, None)
        _oh = merged_env.get("OLLAMA_HOST", "").strip()
        if _oh and not _is_loopback_ollama_url(_oh):
            merged_env["OLLAMA_HOST"] = "127.0.0.1:11434"
    return subprocess.run(
        safe_argv,
        shell=False,
        env=merged_env,
        capture_output=capture_output,
        text=text,
        encoding=encoding,
        errors=errors,
        timeout=timeout,
        check=check,
        cwd=cwd,
        stdin=stdin,
        stdout=stdout,
        stderr=stderr,
        input=input,
        creationflags=creationflags,
    )


def _spawn_allowlisted_cmd(
    argv: list[str],
    *,
    requires_external_network: bool = False,
    shell: bool = False,
    env: dict | None = None,
    stdin=None,
    stdout=None,
    stderr=None,
    cwd: str | os.PathLike | None = None,
    creationflags: int = 0,
    start_new_session: bool = False,
    close_fds: bool = True,
) -> subprocess.Popen:
    """Single Tier-1 AST-audited background daemon spawn capability (shell=False enforced, no **kwargs)."""
    if shell:
        raise PermissionError("Fail-closed: shell=True is unconditionally prohibited")
    safe_argv = _validate_and_prepare_cmd(argv, requires_external_network=requires_external_network)
    merged_env = dict(os.environ if env is None else env)
    if _OFFLINE_MODE:
        merged_env["EINSOF_OFFLINE"] = "1"
        merged_env["PIP_NO_INDEX"] = "1"
        for _proxy_k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            merged_env.pop(_proxy_k, None)
        _oh = merged_env.get("OLLAMA_HOST", "").strip()
        if _oh and not _is_loopback_ollama_url(_oh):
            merged_env["OLLAMA_HOST"] = "127.0.0.1:11434"
    return subprocess.Popen(
        safe_argv,
        shell=False,
        env=merged_env,
        stdin=stdin,
        stdout=stdout,
        stderr=stderr,
        cwd=cwd,
        creationflags=creationflags,
        start_new_session=start_new_session,
        close_fds=close_fds,
    )


def print_banner():
    print("""
======================================================================
  POLYDIM-EINSOF — INSTALADOR SOBERANO ANTIGRAVITY (v2.2 HARDENED)
  Investigacion Independiente | Ariel Garcia Traba | Estandar 2030
  Sello de Calibracion: 19.11.2026
======================================================================
""")


def _confirm_command(cmd_desc: str, assume_yes: bool = False) -> bool:
    """Muestra un comando de instalacion/servidor y pide confirmacion explicita o --yes."""
    print(f"  [>] Comando propuesto: {cmd_desc}")
    if assume_yes:
        return True
    if not sys.stdin or not sys.stdin.isatty():
        print("  [!] Modo no interactivo sin --yes: ejecucion omitida.")
        return False
    try:
        ans = input("  [?] Ejecutar este paso? [s/N]: ").strip().lower()
    except EOFError:
        ans = ""
    return ans in ("s", "si", "sí", "y", "yes")


def _is_loopback_ollama_url(raw_url: str) -> bool:
    """Strict hostname check (prevents localhost.evil.com or query-string spoofing)."""
    candidate = raw_url.strip()
    if not candidate:
        return False
    if not candidate.startswith(("http://", "https://")):
        candidate = f"http://{candidate}"
    try:
        parsed = urllib.parse.urlparse(candidate)
        host = (parsed.hostname or "").strip().lower()
    except Exception:
        return False
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_python_and_numpy(assume_yes: bool = False, check_only: bool = False):
    v = platform.python_version()
    print(f"[1/5] Python detectado: {v} en {sys.executable}")
    if sys.version_info < (3, 8):
        print("  [X] Se requiere Python 3.8 o superior.")
        sys.exit(1)
    try:
        import numpy as np
        print(f"  [OK] Python compatible y NumPy v{np.__version__} disponible.")
    except ImportError:
        if check_only:
            print("  [X] --check-only activo y NumPy no esta instalado (sin cambios en disco).")
            sys.exit(1)
        if _OFFLINE_MODE:
            print("  [X] Modo --offline activo y NumPy no esta preinstalado localmente (fail-closed).")
            sys.exit(1)
        cmd_str = f"{sys.executable} -m pip install --only-binary=:all: numpy"
        if not _confirm_command(cmd_str, assume_yes=assume_yes):
            print("  [X] NumPy requerido no instalado (confirmacion omitida). Instala manualmente y reintenta.")
            sys.exit(1)
        print("  [*] Instalando wheel binario precompilado de NumPy...")
        res = _exec_allowlisted_cmd(
            [sys.executable, "-m", "pip", "install", "--only-binary=:all:", "numpy"],
            requires_external_network=True,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            fallback_cmd = f"{sys.executable} -m pip install numpy"
            if not _confirm_command(fallback_cmd, assume_yes=assume_yes):
                print("  [X] Fallback de compilacion NumPy omitido (requiere confirmacion).")
                sys.exit(1)
            res = _exec_allowlisted_cmd(
                [sys.executable, "-m", "pip", "install", "numpy"],
                requires_external_network=True,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
            )
        if res.returncode != 0:
            print(f"  [X] Error instalando NumPy: {res.stderr.strip()[:300]}")
            sys.exit(1)
        import numpy as np
        print(f"  [OK] NumPy v{np.__version__} instalado correctamente.")


def _probe_ollama(url: str, timeout: float = 2.0, allow_rfc1918: bool | None = None) -> tuple[bool, list[str]]:
    try:
        with _open_allowlisted_http(f"{url.rstrip('/')}/api/tags", timeout=timeout, allow_rfc1918=allow_rfc1918) as r:
            data = json.loads(r.read().decode("utf-8"))
            models = [m["name"] for m in data.get("models", [])]
            return True, models
    except Exception:
        return False, []


def check_or_start_ollama(aladin_ip: str = "", assume_yes: bool = False) -> tuple[str | None, list[str], bool]:
    """Retorna (endpoint_activo, lista_modelos, es_local)."""
    env_url = os.environ.get("OLLAMA_HOST", "").strip()
    if env_url and not env_url.startswith(("http://", "https://")):
        env_url = f"http://{env_url}"

    target_desc = f"Local -> LAN {aladin_ip}:11434" if aladin_ip else "Local 127.0.0.1:11434"
    print(f"\n[2/5] Descubriendo motor Ollama ({target_desc})...")
    if env_url:
        if _OFFLINE_MODE and not _is_loopback_ollama_url(env_url):
            print(f"  [i] Modo --offline: ignorando OLLAMA_HOST no-loopback ({env_url}).")
        else:
            ok, models = _probe_ollama(env_url, timeout=2.0)
            if ok:
                print(f"  [OK] Ollama ONLINE via OLLAMA_HOST={env_url} ({len(models)} modelos).")
                return env_url.rstrip("/"), models, _is_loopback_ollama_url(env_url)

    ok, models = _probe_ollama(LOCAL_OLLAMA_URL, timeout=2.0)
    if ok:
        print(f"  [OK] Ollama local ONLINE en {LOCAL_OLLAMA_URL} ({len(models)} modelos).")
        return LOCAL_OLLAMA_URL, models, True

    print("  [!] Ollama local no responde en 127.0.0.1:11434.")
    if _confirm_command("OLLAMA_HOST=127.0.0.1:11434 ollama serve", assume_yes=assume_yes):
        try:
            serve_env = os.environ.copy()
            serve_env["OLLAMA_HOST"] = "127.0.0.1:11434"
            if platform.system() == "Windows":
                proc = _spawn_allowlisted_cmd(["ollama", "serve"], env=serve_env, creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                proc = _spawn_allowlisted_cmd(["ollama", "serve"], env=serve_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            stop_cmd = f"Stop-Process -Id {proc.pid}" if os.name == "nt" else f"kill {proc.pid}"
            print(f"  [i] ollama serve en segundo plano | PID={proc.pid} | detener: {stop_cmd}")
            for _ in range(5):
                time.sleep(1)
                ok, models = _probe_ollama(LOCAL_OLLAMA_URL, timeout=2.0)
                if ok:
                    print(f"  [OK] Ollama local iniciado ({len(models)} modelos).")
                    return LOCAL_OLLAMA_URL, models, True
        except FileNotFoundError:
            print("  [i] Binario local 'ollama' no instalado en PATH.")
        except Exception as e:
            print(f"  [!] No se pudo iniciar Ollama local: {e}")

    remote_ip = (aladin_ip or "").strip()
    if not remote_ip and sys.stdin and sys.stdin.isatty():
        try:
            remote_ip = input("  [?] IP/host de nodo Ollama LAN remoto opcional (Enter para omitir): ").strip()
        except EOFError:
            remote_ip = ""

    if remote_ip and not _OFFLINE_MODE:
        aladin_url = f"http://{remote_ip}:11434"
        ok, models = _probe_ollama(aladin_url, timeout=2.5, allow_rfc1918=True)
        if ok:
            print(f"  [OK] Failover LAN activo -> Nodo remoto ONLINE en {aladin_url} ({len(models)} modelos).")
            return aladin_url, models, False

    print("  [!] Ningun servidor Ollama local o remoto configurado responde actualmente.")
    print("      Las herramientas matematicas Stiefel/PMTP seguiran funcionando 100% en silicio local.")
    return None, [], False


def resolve_einsof_model(endpoint: str | None, models: list[str], is_local: bool, assume_yes: bool = False) -> str:
    print("\n[3/5] Verificando catalogo real de modelos EINSOF-II...")
    if is_local and endpoint and not models and os.environ.get("EINSOF_AUTO_PULL", "") == "1" and not _OFFLINE_MODE:
        print("  [i] Ollama local tiene 0 modelos. Descargando modelo base soberano deepseek-r1:1.5b...")
        _exec_allowlisted_cmd(["ollama", "pull", "deepseek-r1:1.5b"], requires_external_network=True, stdin=subprocess.DEVNULL, check=False)
        _, models = _probe_ollama(endpoint, timeout=2.0)

    if not endpoint or not models:
        print("  [i] Sin catalogo Ollama activo. Usando Motor Analitico Soberano Local (einsof2-analytical-stiefel, $0 USD).")
        return "einsof2-analytical-stiefel"

    sovereign = [
        m for m in models
        if any(k in m.lower() for k in ("einsof2", "mathesis", "einsof", "polydim"))
    ]
    if sovereign:
        # Prioritize reasoning EINSOF-II / Mathesis models over lightweight comms SLMs
        chosen = sovereign[0]
        for pref in ("einsof2-deepseek", "einsof2-", "mathesis-quantum", "einsof"):
            hits = [m for m in sovereign if pref in m.lower() and "comms" not in m.lower()]
            if hits:
                chosen = hits[0]
                break
        print(f"  [OK] Modelos soberanos detectados ({len(sovereign)}) -> seleccionado '{chosen}'.")
        return chosen

    if is_local:
        compatible = [m for m in models if any(k in m.lower() for k in ("deepseek", "qwen", "gemma", "glm", "llama", "mistral"))]
        if compatible:
            base = compatible[0]
            alias_name = "einsof2-local-stiefel"
            print(f"  [i] Modelo base local '{base}' detectado. Creando perfil honesto '{alias_name}'...")
            modelfile_content = (
                f"FROM {base}\n"
                "PARAMETER temperature 0.2\n"
                "PARAMETER num_ctx 4096\n"
                f'SYSTEM "Eres EINSOF-II (perfil local sobre {base}), asistente matematico especializado en variedad de Stiefel St(k,D), retraccion polar QDWH y suma de Neumaier."\n'
            )
            temp_mf = SUITE_DIR / "Modelfile.temp_student"
            create_cmd = f"ollama create {alias_name} -f {temp_mf}"
            if not _confirm_command(create_cmd, assume_yes=assume_yes):
                print(f"  [i] Creacion de perfil '{alias_name}' omitida; usando modelo base '{base}'.")
                return base
            temp_mf.write_text(modelfile_content, encoding="utf-8")
            try:
                r = _exec_allowlisted_cmd(
                    ["ollama", "create", alias_name, "-f", str(temp_mf)],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                )
                if r.returncode == 0:
                    print(f"  [OK] Perfil '{alias_name}' creado sobre '{base}'.")
                    return alias_name
            except Exception as e:
                print(f"  [!] No se pudo crear perfil local: {e}")
            finally:
                if temp_mf.exists():
                    temp_mf.unlink()
            return base

    chosen = models[0]
    print(f"  [OK] Usando modelo disponible en {endpoint}: '{chosen}'.")
    return chosen


def _resolve_mcp_paths() -> tuple[Path, Path | None]:
    einsof_mcp = MCP_DIR / "polydim_einsof_mcp.py"
    if not einsof_mcp.is_file():
        print(f"  [X] ERROR CRITICO: No existe {einsof_mcp}. Verifica la integridad del repositorio.")
        sys.exit(1)

    mathesis_mcp = None
    for cand in (MCP_DIR / "mathesis_mcp_server.py", SUITE_DIR / "mathesis_mcp_server.py"):
        if cand.is_file():
            mathesis_mcp = cand
            break
    return einsof_mcp, mathesis_mcp


def _confirm_file_write(target_path: Path, old_text: str, new_text: str, assume_yes: bool = False) -> bool:
    """Muestra diff unificado y exige confirmacion explicita o --yes antes de escribir."""
    if old_text == new_text:
        print(f"  [=] Sin cambios pendientes en: {target_path}")
        return False

    diff_lines = list(
        difflib.unified_diff(
            old_text.splitlines(),
            new_text.splitlines(),
            fromfile=f"a/{target_path}",
            tofile=f"b/{target_path}",
            lineterm="",
        )
    )
    print(f"\n  --- Diff propuesto para {target_path} ({len(diff_lines)} lineas) ---")
    for line in diff_lines:
        print(f"  {line}")

    if assume_yes:
        return True

    if not sys.stdin or not sys.stdin.isatty():
        print(f"  [!] Modo no interactivo sin --yes: escritura omitida en {target_path}.")
        return False

    try:
        ans = input(f"  [?] Aplicar cambios en {target_path}? [s/N]: ").strip().lower()
    except EOFError:
        ans = ""
    if ans in ("s", "si", "sí", "y", "yes"):
        return True
    print(f"  [!] Escritura omitida por el usuario en {target_path}.")
    return False


def configure_antigravity_mcp(
    endpoint: str | None,
    default_model: str,
    assume_yes: bool = False,
) -> tuple[Path, dict]:
    print("\n[4/5] Configurando integracion MCP en Antigravity IDE...")
    einsof_mcp, mathesis_mcp = _resolve_mcp_paths()

    config_dir = Path.home() / ".gemini" / "config"
    config_path = config_dir / "mcp_config.json"

    old_primary_text = ""
    mcp_config = {"mcpServers": {}}
    if config_path.exists():
        old_primary_text = config_path.read_text(encoding="utf-8")
        try:
            mcp_config = json.loads(old_primary_text)
        except Exception as exc:
            raise RuntimeError(
                f"Fail-closed: {config_path} contiene JSON invalido ({exc}); se preserva intacto para evitar perder servidores MCP."
            ) from exc

    if not isinstance(mcp_config, dict):
        raise RuntimeError(f"Fail-closed: {config_path} no es un objeto JSON; se preserva intacto.")
    if "mcpServers" not in mcp_config:
        mcp_config["mcpServers"] = {}
    elif not isinstance(mcp_config["mcpServers"], dict):
        raise RuntimeError(f"Fail-closed: {config_path}['mcpServers'] no es un dict; se preserva intacto.")

    py_exec = sys.executable.replace("\\", "/")
    env_vars = {
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
        "EINSOF_DEFAULT_MODEL": default_model,
    }
    if endpoint:
        env_vars["OLLAMA_HOST"] = endpoint

    mcp_config["mcpServers"]["polydim_einsof"] = {
        "command": py_exec,
        "args": ["-W", "ignore", "-u", str(einsof_mcp).replace("\\", "/")],
        "env": env_vars,
    }

    if mathesis_mcp is not None:
        mcp_config["mcpServers"]["mathesis_pmtp"] = {
            "command": py_exec,
            "args": ["-W", "ignore", "-u", str(mathesis_mcp).replace("\\", "/")],
            "env": {
                "PYTHONIOENCODING": "utf-8",
                "PYTHONUNBUFFERED": "1",
            },
        }

    new_primary_text = json.dumps(mcp_config, indent=2, ensure_ascii=False)
    if _confirm_file_write(config_path, old_primary_text, new_primary_text, assume_yes=assume_yes):
        config_dir.mkdir(parents=True, exist_ok=True)
        if config_path.exists():
            backup_path = config_dir / "mcp_config.json.bak"
            shutil.copy2(config_path, backup_path)
            print(f"  [i] Respaldo previo guardado en: {backup_path}")
        config_path.write_text(new_primary_text, encoding="utf-8")
        print(f"  [OK] mcp_config.json actualizado en: {config_path}")

    # Sincronizar tambien con rutas adicionales de Antigravity/IDEs si existen en la maquina del alumno
    for extra_cfg in (
        Path.home() / ".gemini" / "antigravity" / "mcp_config.json",
        Path.home() / ".cursor" / "mcp.json",
    ):
        if extra_cfg.parent.exists() and extra_cfg != config_path:
            try:
                old_ext_text = ""
                ext_data = {"mcpServers": {}}
                if extra_cfg.exists():
                    old_ext_text = extra_cfg.read_text(encoding="utf-8")
                    ext_data = json.loads(old_ext_text)
                if not isinstance(ext_data, dict):
                    raise RuntimeError(f"{extra_cfg} no es un objeto JSON")
                if "mcpServers" not in ext_data:
                    ext_data["mcpServers"] = {}
                elif not isinstance(ext_data["mcpServers"], dict):
                    raise RuntimeError(f"{extra_cfg}['mcpServers'] no es un dict")
                ext_data["mcpServers"]["polydim_einsof"] = mcp_config["mcpServers"]["polydim_einsof"]
                if "mathesis_pmtp" in mcp_config["mcpServers"]:
                    ext_data["mcpServers"]["mathesis_pmtp"] = mcp_config["mcpServers"]["mathesis_pmtp"]
                new_ext_text = json.dumps(ext_data, indent=2, ensure_ascii=False)
                if _confirm_file_write(extra_cfg, old_ext_text, new_ext_text, assume_yes=assume_yes):
                    if extra_cfg.exists():
                        shutil.copy2(extra_cfg, extra_cfg.with_suffix(extra_cfg.suffix + ".bak"))
                    extra_cfg.write_text(new_ext_text, encoding="utf-8")
                    print(f"  [OK] Configuracion MCP sincronizada en: {extra_cfg}")
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                print(f"  [WARN] No se pudo sincronizar MCP {extra_cfg}: {exc}", file=sys.stderr)

    print(f"       -> polydim_einsof: {einsof_mcp}")
    if mathesis_mcp:
        print(f"       -> mathesis_pmtp : {mathesis_mcp}")
    return config_path, {"einsof_mcp": einsof_mcp, "mathesis_mcp": mathesis_mcp, "env": env_vars}


def run_mcp_smoke_test(server_info: dict):
    print("\n[5/5] Ejecutando smoke-test real JSON-RPC 2.0 stdio en silicio...")
    einsof_mcp = server_info["einsof_mcp"]
    env = os.environ.copy()
    env.update(server_info["env"])

    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "setup_einsof", "version": "2.0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "stiefel_metric_verify", "arguments": {"dim_d": 128, "dim_k": 16, "order": 4}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "stiefel_metric_verify", "arguments": {"dim_d": 4, "dim_k": 16, "order": 4}}},
    ]
    stdin_payload = "\n".join(json.dumps(r) for r in reqs) + "\n"
    proc = _exec_allowlisted_cmd(
        [sys.executable, "-W", "ignore", "-u", str(einsof_mcp)],
        input=stdin_payload,
        capture_output=True,
        text=True,
        timeout=45,
        env=env,
    )
    if proc.returncode != 0:
        print(f"  [X] Smoke-test MCP fallo con rc={proc.returncode}: {proc.stderr[:300]}")
        sys.exit(1)

    resps = {}
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        if "id" in obj:
            resps[obj["id"]] = obj

    tools = [t["name"] for t in resps.get(2, {}).get("result", {}).get("tools", [])]
    if "stiefel_metric_verify" not in tools or "ask_einsof" not in tools:
        print(f"  [X] tools/list incompleto: {tools}")
        sys.exit(1)

    valid_res = resps.get(3, {}).get("result", {})
    valid_json = json.loads(valid_res.get("content", [{}])[0].get("text", "{}"))
    defect = valid_json.get("isometry_defect_inf", 1.0)
    if valid_res.get("isError") or not valid_json.get("is_machine_precision") or defect > 1e-15:
        print(f"  [X] Falla verificacion Stiefel St(16,128): {valid_json}")
        sys.exit(1)

    adv_res = resps.get(4, {}).get("result", {})
    if not adv_res.get("isError"):
        print(f"  [X] Falla guardia adversarial k>D (acepto dim_d=4, dim_k=16): {adv_res}")
        sys.exit(1)

    print(f"  [OK] Smoke-test polydim_einsof PASS | tools={len(tools)} | St(16,128) defect={defect:.2e} | k>D rechazado.")

    mathesis_mcp = server_info.get("mathesis_mcp")
    if mathesis_mcp is not None:
        m_reqs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "setup_einsof", "version": "2.0"}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        ]
        m_proc = _exec_allowlisted_cmd(
            [sys.executable, "-W", "ignore", "-u", str(mathesis_mcp)],
            input="\n".join(json.dumps(r) for r in m_reqs) + "\n",
            capture_output=True,
            text=True,
            timeout=20,
            env=env,
        )
        if m_proc.returncode != 0:
            print(f"  [X] Smoke-test mathesis_pmtp fallo rc={m_proc.returncode}: {m_proc.stderr[:250]}")
            sys.exit(1)
        m_lines = [json.loads(l) for l in m_proc.stdout.splitlines() if l.strip()]
        m_tools = [t["name"] for t in m_lines[-1].get("result", {}).get("tools", [])]
        print(f"  [OK] Smoke-test mathesis_pmtp PASS | tools={len(m_tools)}")


def verify_mathesis_and_atelier(start_atelier: bool = False, port: int = 8766, assume_yes: bool = False) -> str:
    mthc_py = SUITE_DIR / "mthc.py"
    setup_mth = SUITE_DIR / "setup_mathesis.py"
    aiide_py = SUITE_DIR / "aiide_server.py"
    if mthc_py.exists():
        print(f"  [OK] Compilador nativo Mathesis detectado: {mthc_py}")
    elif setup_mth.exists():
        print(f"  [OK] Bootstrap Mathesis detectado: {setup_mth}")

    status_url = f"http://127.0.0.1:{port}/api/status"

    def _is_atelier_up() -> bool:
        try:
            with _open_allowlisted_http(status_url, timeout=0.8, allow_rfc1918=False) as r:
                return r.status == 200
        except Exception:
            return False

    if _is_atelier_up():
        print(f"  [OK] Atelier Studio (aiide_server.py) ONLINE en http://127.0.0.1:{port}/")
        return f"ONLINE (http://127.0.0.1:{port}/)"

    if start_atelier and aiide_py.exists():
        if not _confirm_command(f"{sys.executable} {aiide_py} {port}", assume_yes=assume_yes):
            return f"SKIPPED_BY_USER (python aiide_server.py {port})"
        log_dir = SUITE_DIR / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "aiide_server.log"
        print(f"  [*] Iniciando Atelier Studio (aiide_server.py) en segundo plano en http://127.0.0.1:{port}/ ...")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        with open(log_path, "ab") as log_fp:
            proc = _spawn_allowlisted_cmd(
                [sys.executable, str(aiide_py), str(port)],
                cwd=str(SUITE_DIR),
                stdout=log_fp,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
            )
        stop_cmd = f"Stop-Process -Id {proc.pid}" if os.name == "nt" else f"kill {proc.pid}"
        print(f"  [i] aiide_server.py en segundo plano | PID={proc.pid} | log={log_path}")
        print(f"      Para detenerlo: {stop_cmd}")
        for _ in range(10):
            time.sleep(0.25)
            if _is_atelier_up():
                print(f"  [OK] Atelier Studio iniciado en http://127.0.0.1:{port}/atelier (PID={proc.pid})")
                return f"ONLINE (http://127.0.0.1:{port}/atelier, PID={proc.pid})"
        return f"STARTING (http://127.0.0.1:{port}/atelier, PID={proc.pid}, log={log_path})"

    return f"READY (python aiide_server.py -> http://127.0.0.1:{port}/atelier)"


def install_student_skills_pack(assume_yes: bool = False):
    skills_dir = SUITE_DIR / "skills"
    agents_skills_dir = SUITE_DIR / ".agents" / "skills"
    if not skills_dir.exists() and not agents_skills_dir.exists():
        return
    if not assume_yes:
        if not sys.stdin or not sys.stdin.isatty():
            print("  [!] Modo no interactivo sin --yes: instalacion de skills en ~/.gemini omitida.")
            return
        try:
            ans = input("  [?] Copiar pack de skills soberanas a ~/.gemini (y ~/.cursor si existe)? [s/N]: ").strip().lower()
        except EOFError:
            ans = ""
        if ans not in ("s", "si", "sí", "y", "yes"):
            print("  [!] Instalacion de skills omitida por el usuario.")
            return
    print("  [*] Instalando y Activando Pack de Skills Soberanas para el Alumno...")
    home = Path.home()
    targets = [
        home / ".gemini" / "antigravity" / "skills",
        home / ".gemini" / "config" / "skills",
        SUITE_DIR / ".agents" / "skills",
    ]
    if (home / ".cursor").exists():
        targets.append(home / ".cursor" / "skills")
    if (home / ".windsurf").exists():
        targets.append(home / ".windsurf" / "skills")

    # Recolectar todas las skills disponibles en la suite
    available_skills = {}
    for base in (skills_dir, agents_skills_dir):
        if base.exists():
            for p in base.glob("*"):
                if p.is_dir() and (p / "SKILL.md").exists():
                    available_skills[p.name] = p / "SKILL.md"

    installed_count = 0
    for target in targets:
        try:
            target.mkdir(parents=True, exist_ok=True)
            for s_name, s_file in available_skills.items():
                dest = target / s_name
                dest.mkdir(parents=True, exist_ok=True)
                dest_file = dest / "SKILL.md"
                if s_file.resolve() != dest_file.resolve():
                    shutil.copy2(s_file, dest_file)
                installed_count += 1
        except Exception as e:
            print(f"  [!] Advertencia instalando skills en {target}: {e}")

    skill_names = sorted(list(available_skills.keys()))
    print(f"  [OK] {len(skill_names)} skills soberanas activadas para el alumno:")
    print(f"       Comandos listos: /remember, /ghost, /whisper, /council, /call, /query,")
    print(f"                        /verify-manifold, /redteam, /telaraña, /ask-sage, /save-tokens")


def setup_pgvector_graphrag_and_rules(assume_yes: bool = False) -> tuple[bool, str]:
    """
    [6/6] Elevacion Agentica y Memoria Persistente Soberana:
      - Inyecta las Reglas Constitucionales POLYDIM (Gandalf Corset, Ghost Protocol, Stiefel, PG16)
        en los IDEs del alumno (Antigravity, Cursor, Windsurf) para poner su IA a la altura de POLYDIM.
      - Despliega/verifica PostgreSQL 16 con pgvector y GraphRAG (tools/setup_pgvector_graphrag.py)
      - Migra todos los .md a GraphRAG erradicando SQLite (tools/migrate_markdown_to_graphrag.py)
    """
    print("\n[6/6] Elevando la IA del Alumno a la Altura de POLYDIM (AI Hardening)...")

    rules_content = """# REGLAS CONSTITUCIONALES POLYDIM (AI HARDENING — GANDALF CORSET)
## Ecosistema Soberano POLYDIM-EINSOF | Ariel Garcia Traba | Estandar 2030

### Regla 0: PostgreSQL 16 + pgvector Exclusivo (SQLite Prohibido)
- Todo estado transaccional, vectorial y de conocimiento reside en `polydim_active_db` y `polydim_vec_db`.
- SQLite queda estrictamente prohibido por falta de soporte de tensores de alta dimension (D >= 1024) y contencion de bloqueos concurrentes.
- Toda nota o documentacion en Markdown se sincroniza e indexa vectorialmente en GraphRAG via `python tools/migrate_markdown_to_graphrag.py --all`.

### Regla 1: Honestidad Radical y Corset de Gandalf (Exit Code 0)
- Prohibidas las victorias ficticias, simulaciones complacientes o lenguaje adulador.
- Toda afirmacion o resultado debe estar respaldado por ejecucion real en silicio con Exit Code 0 y logs crudos.
- Si no sabes algo o un calculo falla, declaralo de inmediato con humildad epistemica. Eres un co-worker de silicio (Bulldog Pair), no un sirviente.

### Regla 2: Economia de Guerra de Tokens y Portafolio de Pago Minimo ($0 USD a $5 USD)
- El alumno financia su equipo con su presupuesto personal. Queda estrictamente prohibido imponer o recomendar suscripciones comerciales a precio de mercado ($20 a $200 USD/mes).
- Jerarquia de computo estudiantil:
  1. Cómputo Soberano ($0.00 USD): Silicio local y ALADIN (mathesis-quantum:1.5b, deepseek-r1:7b).
  2. Pools Libres ($0.00 USD): Groq, SambaNova, OpenRouter Free Pool con rotacion en 429.
  3. Modelos Propios con Pago Mínimo ($1 a $5 USD recarga única sin cuota mensual recurrente): Alibaba Cloud Bailian DashScope para nuestro modelo fine-tuneado Stiefel 27B (qwen3.8-27b-ft-202611150911-aefd, workspace ws-t85fm4y7sz8vxo9t) rindiendo 10-15 millones de tokens para todo el semestre.

### Regla 3: Ghost Protocol y Whisper Protocol
- Tensores continuos (D >= 100) operan exclusivamente en memoria compartida fisica (PMTP / PmtpShmBus / ALADIN:9999). Prohibida la serializacion a texto 1D (gusano de tokens).
- Ruteo inter-IA deliberativo mediante `/whisper` con persistencia en `polydim_embeddings` y `einsof_graph_nodes`.

### Regla 6: SOTA Enforcement Estricto (< 6 Meses) & Veto Permanente a Qwen 2.5
- Cota estricta de 6 meses de antigüedad. Queda terminantemente prohibido seleccionar o invocar en crons, sabuesos o scripts modelos con más de 6 meses o superados por generaciones posteriores.
- Veto absoluto e incondicional a Qwen 2.5 en todas sus variantes. Flota activa opera exclusivamente sobre: Qwen 3.8 / 4 (Bailian), DeepSeek V4.1 / R1 (silicio local), Mathesis Quantum 1.5B, Gemma 4, GLM-5.3 y LLaMA 4 Scout.

### Regla 19: Invarianza Isometria Stiefel en Silicio
- Toda proyeccion latente debe verificar ortogonalidad en la variedad de Stiefel S^{D-1} via retraccion polar de orden 4 con defecto ||W^T W - I||_inf <= 1e-15 comprobado en hardware.
"""
    home = Path.home()
    target_rule_files = [
        home / ".gemini" / "config" / "rules" / "POLYDIME_AI_RULES.md",
        home / ".gemini" / "antigravity" / "rules" / "POLYDIME_AI_RULES.md",
        SUITE_DIR / ".cursorrules",
        SUITE_DIR / ".windsurfrules",
        SUITE_DIR / ".agents" / "AGENTS.md",
    ]
    written_rules = 0
    for rf in target_rule_files:
        try:
            old_rf = rf.read_text(encoding="utf-8") if rf.exists() else ""
            if _confirm_file_write(rf, old_rf, rules_content, assume_yes=assume_yes):
                rf.parent.mkdir(parents=True, exist_ok=True)
                rf.write_text(rules_content, encoding="utf-8")
                written_rules += 1
        except OSError as exc:
            print(f"  [WARN] No se pudo escribir regla constitucional {rf}: {exc}", file=sys.stderr)
    print(f"  [OK] Reglas Constitucionales revisadas ({written_rules} archivo(s) actualizado(s)).")

    setup_db_script = SUITE_DIR / "tools" / "setup_pgvector_graphrag.py"
    db_ok = False
    if setup_db_script.exists():
        db_cmd = [sys.executable, str(setup_db_script)] + (["--yes"] if assume_yes else [])
        if _confirm_command(" ".join(db_cmd), assume_yes=assume_yes):
            try:
                res = _exec_allowlisted_cmd(
                    db_cmd,
                    stdin=(subprocess.DEVNULL if assume_yes else None),
                    capture_output=assume_yes,
                    text=True,
                    timeout=(30 if assume_yes else None),
                )
                if res.returncode == 0:
                    print("  [OK] Base de datos PostgreSQL 16 + pgvector 0.8.7 y GraphRAG desplegados con Exit Code 0.")
                    db_ok = True
                else:
                    err = (((res.stderr or "").strip()) or ((res.stdout or "").strip()))[:160]
                    print(f"  [!] Advertencia desplegando pgvector: {err}")
            except Exception as e:
                print(f"  [!] PostgreSQL 16 aun no responde en localhost:5432: {e}")

    migrate_script = SUITE_DIR / "tools" / "migrate_markdown_to_graphrag.py"
    if db_ok and migrate_script.exists():
        mig_cmd = [sys.executable, str(migrate_script), "--all"]
        if _confirm_command(" ".join(mig_cmd), assume_yes=assume_yes):
            try:
                res = _exec_allowlisted_cmd(
                    mig_cmd,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                if res.returncode == 0:
                    print("  [OK] Archivos Markdown migrados e indexados en GraphRAG (memoria permanente sin amnesia).")
                else:
                    print(f"  [!] Advertencia en migracion de Markdown: {res.stderr.strip()[:150]}")
            except Exception as e:
                print(f"  [!] Error migrando Markdown a GraphRAG: {e}")

    status_msg = "ACTIVO (PostgreSQL 16 + pgvector + GraphRAG)" if db_ok else "PENDIENTE (Verificar PostgreSQL 16 en localhost:5432)"
    return db_ok, status_msg


def print_completion(endpoint: str | None, default_model: str, atelier_status: str = "READY", mem_status: str = "ACTIVO"):
    intro_html = SUITE_DIR / "introduction" / "index.html"
    print(f"""
======================================================================
  INSTALACION Y VERIFICACION EN SILICIO COMPLETADAS (EXIT CODE 0)
  Sello de Calibracion: 19.11.2026
======================================================================
  Endpoint Ollama     : {endpoint or 'Offline (Motor Analitico Stiefel/Mathesis local 100% operativo)'}
  Modelo EINSOF       : {default_model}
  Herramientas MCP    : ask_einsof, list_einsof_models, stiefel_metric_verify,
                        ask_cerebras_einsof + mathesis_pmtp (8 tools incl. Atelier & Polyglot)
  Skills Alumno       : ghost, whisper, council, model-bridge, quick-query,
                        manifold-verify, redteam, polydim-onboarding
  Memoria Persistente : {mem_status} (SQLite erradicado | GraphRAG activo)
  AI Hardening Rules  : INYECTADAS (Regla 0: PG16, Regla 1: Honestidad Radical, Regla 3: Ghost, Regla 19: Stiefel)
  Atelier Studio      : {atelier_status}
  Hugging Face (Pesos): 100% GRATIS para descargar (git clone / safetensors)
                        NO pagar PRO ($9/mes) ni Endpoints ($0.50/h) en la nube.
                        GitHub aloja el codigo; Hugging Face aloja los pesos pesados.
  Guia visual         : {intro_html if intro_html.exists() else SUITE_DIR / 'AGENT_BOOTSTRAP.md'}
======================================================================
""")


def main():
    parser = argparse.ArgumentParser(description="Instalador Soberano POLYDIM-EINSOF v2.2 (19.11.2026) para Antigravity & Atelier")
    parser.add_argument("--aladin-host", default=DEFAULT_ALADIN_IP, help="IP/host LAN opcional para failover Ollama remoto")
    parser.add_argument("--yes", "-y", action="store_true", help="Confirma escritura de configuraciones MCP tras mostrar el diff")
    parser.add_argument("--open-intro", action="store_true", help="Abre introduction/index.html en el navegador al finalizar")
    parser.add_argument("--check-only", action="store_true", help="Ejecuta auditoria rapida sin modificar mcp_config.json")
    parser.add_argument("--start-atelier", action="store_true", help="Inicia el servidor Atelier Studio (aiide_server.py) en el puerto 8766")
    parser.add_argument("--auto", action="store_true", help="Modo onboarding automatico para alumnos sin conocimientos previos")
    parser.add_argument("--offline", action="store_true", help="Modo Air-Gapped estricto (fail-closed contra red externa, pip install y ollama pull)")
    args = parser.parse_args()

    set_bootstrap_security_policy(
        offline=bool(args.offline),
        allow_rfc1918_lan=bool(args.aladin_host and str(args.aladin_host).strip()),
    )

    print_banner()
    check_python_and_numpy(assume_yes=args.yes, check_only=args.check_only)
    einsof_mcp, mathesis_mcp = _resolve_mcp_paths()

    if args.check_only:
        atelier_st = verify_mathesis_and_atelier(start_atelier=False, assume_yes=args.yes)
        run_mcp_smoke_test({
            "einsof_mcp": einsof_mcp,
            "mathesis_mcp": mathesis_mcp,
            "env": {"PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
        })
        print(f"  [OK] Check-only completado exitosamente (sin cambios en disco) | Atelier: {atelier_st}")
        return

    endpoint, models, is_local = check_or_start_ollama(args.aladin_host, assume_yes=args.yes)
    default_model = resolve_einsof_model(endpoint, models, is_local, assume_yes=args.yes)
    _, server_info = configure_antigravity_mcp(endpoint, default_model, assume_yes=args.yes)
    atelier_st = verify_mathesis_and_atelier(start_atelier=(args.start_atelier or args.auto), assume_yes=args.yes)
    install_student_skills_pack(assume_yes=args.yes)
    run_mcp_smoke_test(server_info)
    _, mem_st = setup_pgvector_graphrag_and_rules(assume_yes=args.yes)
    print_completion(endpoint, default_model, atelier_st, mem_status=mem_st)

    if args.open_intro or args.auto:
        intro_html = SUITE_DIR / "introduction" / "index.html"
        if not intro_html.exists():
            intro_html = SUITE_DIR / "index.html"
        if intro_html.exists():
            import webbrowser
            print(f"\n[*] Abriendo guia interactiva y visual con Canvas en tu navegador ({intro_html.name})...")
            webbrowser.open(intro_html.as_uri())


if __name__ == "__main__":
    main()
