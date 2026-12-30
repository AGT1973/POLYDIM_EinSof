#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
OS-Aware Runtime Dispatcher for Mathesis Bio Bridge
===================================================
Detects the active OS (Windows, Linux, macOS), checks whether WSL2 has an
installed Linux distro (not merely the wsl.exe stub), resolves native vs WSL2
tool commands, translates Windows <-> WSL paths, and selects the matching
Mathesis binary target (win64 PE32+ vs linux64 ELF64) and SHM backend.
"""

from __future__ import annotations

import importlib.util
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class ToolResolution:
    tool: str
    available: bool
    backend: str  # "native" | "wsl2" | "python_pkg" | "missing"
    command_prefix: Tuple[str, ...]
    resolved_path: Optional[str]
    install_hint: str


@dataclass(frozen=True)
class PlatformProfile:
    os_family: str            # "windows" | "linux" | "macos" | "unknown"
    os_release: str
    arch: str
    mathesis_target: str      # "win64" | "linux64"
    binary_ext: str           # ".exe" | ""
    shm_backend: str          # "shared_memory" | "memfd"
    wsl2_ready: bool
    wsl2_distros: Tuple[str, ...]
    tools: Dict[str, ToolResolution] = field(default_factory=dict)


def detect_os_family(system_name: Optional[str] = None) -> str:
    sys_low = (system_name or platform.system()).strip().lower()
    if sys_low.startswith("win"):
        return "windows"
    if sys_low.startswith("linux"):
        return "linux"
    if sys_low in ("darwin", "macos"):
        return "macos"
    return "unknown"


def to_wsl_path(win_path: str | Path) -> str:
    """Converts a Windows path like E:\\Polydim\\a.fastq into /mnt/e/Polydim/a.fastq."""
    s = str(win_path).strip()
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", s)
    if m:
        drive = m.group(1).lower()
        rest = m.group(2).replace("\\", "/")
        return f"/mnt/{drive}/{rest}"
    return s.replace("\\", "/")


def from_wsl_path(wsl_path: str) -> str:
    """Converts /mnt/e/Polydim/a.fastq into E:\\Polydim\\a.fastq."""
    s = wsl_path.strip()
    m = re.match(r"^/mnt/([a-zA-Z])/(.*)$", s)
    if m:
        drive = m.group(1).upper()
        rest = m.group(2).replace("/", "\\")
        return f"{drive}:\\{rest}"
    return s


def _probe_wsl2_distros() -> Tuple[bool, Tuple[str, ...]]:
    wsl_exe = shutil.which("wsl")
    if not wsl_exe:
        return False, ()
    try:
        proc = subprocess.run(
            [wsl_exe, "--list", "--quiet"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
        )
        if proc.returncode != 0:
            return False, ()
        raw = proc.stdout.decode("utf-16le", errors="ignore").replace("\x00", "")
        distros = tuple(line.strip() for line in raw.splitlines() if line.strip())
        # Guard against Windows stub returning localized help text
        if not distros or any("copyright" in d.lower() or "uso:" in d.lower() for d in distros):
            return False, ()
        return True, distros
    except Exception:
        return False, ()


def _which_in_wsl(binary: str) -> Optional[str]:
    wsl_exe = shutil.which("wsl")
    if not wsl_exe:
        return None
    try:
        proc = subprocess.run(
            [wsl_exe, "which", binary],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip().splitlines()[0]
    except Exception:
        pass
    return None


def _install_hint(tool: str, os_family: str) -> str:
    hints = {
        "biopython": {
            "windows": "py -3.15 -m pip install biopython",
            "linux": "python3 -m pip install biopython",
            "macos": "python3 -m pip install biopython",
        },
        "blastn": {
            "windows": "winget install NCBI.BLAST  (o en WSL2: sudo apt install ncbi-blast+)",
            "linux": "sudo apt install ncbi-blast+  (o conda install -c bioconda blast)",
            "macos": "brew install blast",
        },
        "fastqc": {
            "windows": "Instalar Java + FastQC, o en WSL2: sudo apt install fastqc",
            "linux": "sudo apt install fastqc  (o conda install -c bioconda fastqc)",
            "macos": "brew install fastqc",
        },
        "Rscript": {
            "windows": "winget install RProject.R  && Rscript -e \"BiocManager::install('DESeq2')\"",
            "linux": "sudo apt install r-base && Rscript -e \"BiocManager::install('DESeq2')\"",
            "macos": "brew install r && Rscript -e \"BiocManager::install('DESeq2')\"",
        },
    }
    return hints.get(tool, {}).get(os_family, f"Install {tool} for {os_family}")


def resolve_tool(tool: str, os_family: str, wsl2_ready: bool) -> ToolResolution:
    if tool == "biopython":
        has_bio = importlib.util.find_spec("Bio") is not None
        return ToolResolution(
            tool="biopython",
            available=has_bio,
            backend="python_pkg" if has_bio else "missing",
            command_prefix=(),
            resolved_path="Bio" if has_bio else None,
            install_hint=_install_hint("biopython", os_family),
        )

    native_path = shutil.which(tool)
    if native_path:
        return ToolResolution(
            tool=tool,
            available=True,
            backend="native",
            command_prefix=(native_path,),
            resolved_path=native_path,
            install_hint="",
        )

    # On Windows, fallback transparently to WSL2 if a Linux distro is active
    if os_family == "windows" and wsl2_ready:
        wsl_path = _which_in_wsl(tool)
        if wsl_path:
            return ToolResolution(
                tool=tool,
                available=True,
                backend="wsl2",
                command_prefix=("wsl", wsl_path),
                resolved_path=wsl_path,
                install_hint="",
            )

    return ToolResolution(
        tool=tool,
        available=False,
        backend="missing",
        command_prefix=(),
        resolved_path=None,
        install_hint=_install_hint(tool, os_family),
    )


def detect_platform_profile() -> PlatformProfile:
    os_family = detect_os_family()
    wsl2_ready, wsl2_distros = _probe_wsl2_distros() if os_family == "windows" else (False, ())
    mathesis_target = "win64" if os_family == "windows" else "linux64"
    binary_ext = ".exe" if os_family == "windows" else ""
    shm_backend = "memfd" if (os_family == "linux" and hasattr(os, "memfd_create")) else "shared_memory"

    tools = {
        t: resolve_tool(t, os_family=os_family, wsl2_ready=wsl2_ready)
        for t in ("biopython", "blastn", "blastp", "fastqc", "Rscript")
    }
    return PlatformProfile(
        os_family=os_family,
        os_release=platform.release(),
        arch=platform.machine(),
        mathesis_target=mathesis_target,
        binary_ext=binary_ext,
        shm_backend=shm_backend,
        wsl2_ready=wsl2_ready,
        wsl2_distros=wsl2_distros,
        tools=tools,
    )


def build_os_command(
    resolution: ToolResolution,
    args: List[str],
    path_arg_indices: Optional[List[int]] = None,
) -> List[str]:
    """
    Constructs an OS-appropriate argv list. If backend == 'wsl2', translates
    Windows paths at `path_arg_indices` into /mnt/<drive>/... automatically.
    """
    if not resolution.available:
        raise FileNotFoundError(
            f"Tool '{resolution.tool}' not installed ({resolution.backend}). "
            f"Install: {resolution.install_hint}"
        )
    idx_set = set(path_arg_indices or [])
    final_args = [
        to_wsl_path(a) if (resolution.backend == "wsl2" and i in idx_set) else a
        for i, a in enumerate(args)
    ]
    return list(resolution.command_prefix) + final_args
