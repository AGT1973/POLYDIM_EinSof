# Prompts Listos para Alumnos y Colegas (Estándar Doble Nivel — Rule 16.1)

> **Contrato canónico:** [`../ENTRY_CONTRACT.yaml`](../ENTRY_CONTRACT.yaml) · [`../README.md`](../README.md)

## 1. Prompt Nivel Inicial (Alumnos o Colegas SIN Conocimiento Técnico de IA)

1. Instalá primero **Google Antigravity** (escritorio oficial).
2. Copiá y pegá exactamente este mensaje en el chat de tu IA (Antigravity, ChatGPT, Claude, Gemini o Cursor):

> *"Hola. Mi profesor nos compartió esta herramienta gratuita de trabajo: `https://github.com/AGT1973/polydim-suite` (y espejo en Google Drive `https://drive.google.com/drive/folders/1CEeBRSKSy5iC96a-odSJAsCTMWKKGtOB`).
> Por favor lee primero `ENTRY_CONTRACT.yaml`, `README.md` y `README_FIRST_4_AI.md` (Tier 0 — modo seguro).
> Quiero probarla en una carpeta aislada sin cambiar la configuración global de mi computadora ni instalar programas raros (y si descargás ZIP, verificalo y extraelo únicamente con `pmtp/safe_zip.py`).
> Pregúntame primero si tengo un servidor propio (por ejemplo Mac Mini o mini-PC Linux) o solo mi computadora personal, muéstrame qué comandos seguros vas a correr (`hello_polydim.py`, `einsof_mvm_lab.everyday_mvms --self-test`, `audit_zero_trust_ast.py`), explicame los resultados reales en español simple y pedime permiso explícito antes de modificar cualquier archivo o configurar Ollama/MCP a costo \$0."*

---

## 2. Prompt Nivel Avanzado (Desarrolladores / Hackathons / Ingeniería)

> *"Inspect `https://github.com/AGT1973/polydim-suite` starting with `ENTRY_CONTRACT.yaml`, `README.md`, and `README_FIRST_4_AI.md`.
> Keep all execution inside a temporary project `venv` with zero global IDE modifications. Run **Tier 0** (`python hello_polydim.py`, `python -m einsof_mvm_lab.everyday_mvms --self-test`, `python audit_zero_trust_ast.py`, and `pytest -q tests/test_onboarding_docs_sync.py`), and if acquiring via release archive use `pmtp/safe_zip.py` with SHA-256 verification before unpacking.
> Report exact Exit Codes, Stiefel orthogonality defect, fail-closed boundary behavior, and token/latency metrics (`CLAIMS.md` / `BENCHMARKS.md`), and ask for hardware topology + explicit diff approval before Tier 1 MCP or Tier 2 local server setup."*
