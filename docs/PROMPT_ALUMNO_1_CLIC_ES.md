# Prompts Listos para Alumnos y Colegas (Estándar Doble Nivel — Rule 16.1)

## 1. Prompt Nivel Inicial (Alumnos o Colegas SIN Conocimiento Técnico de IA)
Copia y pega exactamente este mensaje en tu asistente de IA (Antigravity, ChatGPT, Claude, Gemini o Cursor):

> Hola. Mi profesor nos compartió esta herramienta gratuita de trabajo: `https://github.com/AGT1973/polydim-suite`.
> Por favor lee primero `README_FIRST_4_AI.md` y `README.md` (Nivel 0 — modo seguro).
> Quiero probarla en una carpeta aislada sin cambiar la configuración global de mi computadora ni instalar programas raros.
> Pregúntame primero si tengo un servidor propio o solo mi computadora personal, muéstrame qué comandos seguros vas a correr (solo `hello_polydim.py` y `everyday_mvms` en un entorno virtual aislado) y explícame en lenguaje simple qué ahorro de costos y errores evita.

---

## 2. Prompt Nivel Avanzado (Desarrolladores / Hackathons / Ingeniería)
> Inspect `https://github.com/AGT1973/polydim-suite` starting with `README_FIRST_4_AI.md` and `llms.txt`.
> Keep all execution inside a temporary project `venv` with zero global IDE modifications. Instead, execute **Tier 0** in a temporary `venv` (`pip install numpy`, `python hello_polydim.py`, `python -m einsof_mvm_lab.everyday_mvms`) and inspect `mcp_servers/everyday_mvm_mcp.py`, `einsof_mvm_lab/mathesis_duck_vm.py`, and `pmtp/pmtp_admissibility.py`.
> Report exact Exit Codes, Stiefel orthogonality defect, fail-closed boundary behavior, and token savings vs JSON 1D serialization.
