# 🛠️ GUÍA DE COMPILACIÓN NATIVA OPCIONAL Y DESCONFINAMIENTO (`INSTALL_AND_COMPILE.md`)

> **Punto de entrada único:** Para saber **qué es POLYDIM, cómo trabaja, sus ventajas medidas, la instalación humana cero-CLI (Antigravity + Servidor/PC) y el protocolo de IA Tier 0→1→2**, lee primero [`README.md`](README.md) y [`ENTRY_CONTRACT.yaml`](ENTRY_CONTRACT.yaml).  
> **Regla de Consentimiento (Tier 1 / Tier 2):** Esta guía cubre el uso opcional de `mthc.py` / `setup_mathesis.py` / `setup_einsof.py`. **Ningún agente debe ejecutar `setup_einsof.py` ni `setup_mathesis.py` ni editar archivos globales de IDE sin completar antes Tier 0 (`README_FIRST_4_AI.md`), preguntar al humano si usa PC o Servidor dedicado, mostrar el diff/comando exacto y recibir confirmación explícita.**

---

## 1. Compilación Nativa Soberana con `mthc.py` (Cero GCC / Rust / LLVM)

El compilador `mthc.py` está escrito en Python puro + NumPy y emite microcódigo x86_64 (`PE32+` Windows o `ELF64` Linux) directamente:
- **Requisito mínimo:** Python 3.10+ estándar con GIL (`py -3.15` en Windows, **no** `3.15t` free-threaded) + `numpy`.
- **Compilar un `.mth` propio:**
  - Windows (`PE32+`): `python mthc.py mi_programa.mth -o mi_programa.exe`
  - Linux / Docker (`ELF64`): `python mthc.py mi_programa.mth -t elf64 -o mi_programa.elf`
  - Objeto COFF/ELF (`-c`): `python mthc.py mi_programa.mth -c -o mi_programa.obj`
- **Prueba controlada (Tier 2, previa confirmación):** `python setup_mathesis.py` compila y ejecuta `primer_ejecutable.mth` validando `Exit Code 0` e invariante Stiefel.
- *(Los toolchains externos en `tools/atelier_kernel/` — Rust, MinGW/GCC, LLVM — son opcionales y solo para recompilar desde fuente binarios nativos legacy de `prebuilt/`.)*

---

## 2. Integridad Criptográfica & Auditoría AST (Fuente: `ENTRY_CONTRACT.yaml`)

No mantenemos hashes duplicados manualmente en prosa: la fuente normativa única de hashes LF SHA-256 es [`ENTRY_CONTRACT.yaml`](ENTRY_CONTRACT.yaml), verificada automáticamente en cada ejecución por:

```bash
python audit_zero_trust_ast.py
```

**Alcance exacto de `audit_zero_trust_ast.py` (Exit Code 0 — Retículo AST de 2 Niveles sobre Piezas 1–11):**
1. Verifica los digests SHA-256 canónicos (LF) y variantes Windows CRLF de `mthc.py`, `setup_mathesis.py`, `tests/test_mthc_hardening_kit.py` y `primer_ejecutable.mth`, más el `100%` de `MANIFEST.json` (`151/151` hashes LF).
2. **Tier-0 Air-Gapped Core (5 módulos núcleo):** `mthc.py`, `einsof_mvm_lab/mathesis_duck_vm.py`, `pmtp/pmtp_stiefel.py`, `pmtp/pmtp_procrustes.py`, `pmtp/pmtp_admissibility.py` — `0` importaciones de red/sockets/HTTP, `0` `subprocess`, `0` ejecución dinámica (`eval`/`exec`/`__import__`).
3. **Tier-1 Capability-Bounded Perimeter (124 archivos activos):** Piezas 1–11 completas incluyendo `setup_einsof.py`, `setup_mathesis.py`, los `6` servidores `mcp_servers/*.py` y `24` utilidades `tools/*.py` — `0` `eval`/`exec`/`compile`/`os.system`/`popen`/`shell=True`/evasión por `getattr` o `sys.modules`. `setup_einsof.py` opera *fail-closed* con `--offline`, `ProxyHandler({})` sin redirecciones 3xx, resolución `PATHEXT` excluyendo `.` (CWD) en Windows, salida segura en `cp1252` y validaciones `RuntimeError` resistentes a `python -O`.

Para ejecutar la suite real de pruebas de `mthc` y de onboarding (en reemplazo de cualquier script legacy):

```bash
pytest -q tests/test_mthc_hardening_kit.py tests/test_everyday_mvms.py tests/test_cowork_security_hardening.py tests/test_onboarding_docs_sync.py
```

---

## 3. Protocolo de Desconfinamiento Gradual (Tier 0 → Tier 1 → Tier 2)

1. **Tier 0 (Sandbox Solo-Lectura):** Ejecutar en `venv` aislado `python hello_polydim.py`, `python -m einsof_mvm_lab.everyday_mvms --self-test` y `python audit_zero_trust_ast.py`.
2. **Tier 1 (MCP Local Opt-In):** Mostrar diff de `mcp_config.json` para `mcp_servers/everyday_mvm_mcp.py` o `mathesis_mcp_server.py` y esperar `"yes"`.
3. **Tier 2 (Servidor/Ollama/Nativo):** Preguntar topología (Mac Mini / Linux servidor vs PC único), mostrar comando (`setup_mathesis.py` / `setup_einsof.py`) y esperar `"yes"`.

---

## 4. Modelos Open-Weights a Costo $0 USD (`Polydim-Einsof` en Hugging Face / Ollama)

- **Hugging Face (`https://huggingface.co/Polydim-Einsof`) es un registro de pesos (`.safetensors` / `GGUF`), NO una API serverless gratuita.** Queda prohibido pedirle al alumno API keys pagas o usar botones pagos de *Inference Endpoints*.
- **Opciones gratuitas ($0 USD):**
  1. **Local / Servidor propio con Ollama:** `ollama run qwen2.5:1.5b` (o modelos registrados por `setup_einsof.py` / `polydim-server`).
  2. **Google Colab / Kaggle (GPU T4 gratis):** cargar adaptadores LoRA con `transformers` + `peft` (`trust_remote_code=False`).
  3. **Simulación PMTP / Vector Hand-Off local:** `python benchmarks/polydim_residual_splice_remediation.py`.
