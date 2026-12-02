# Guía de Uso: MVM (*Micro Vector Model*) / Mini IA Vectorial (*Hormigas Digitales*)

## 1. ¿Qué es un MVM o una Mini IA Vectorial (*Hormiga Digital*)?
- **Por dentro (sin texto humano, 0 tokens):** Una **Mini IA Vectorial** (`MVM`, *Micro Vector Model*) no "conversa" en palabras humanas consigo misma; trabaja directamente con **vectores matemáticos** y código nativo **Mathesis (`.mth`)**. Cuando varias trabajan juntas pasándose el resultado en memoria compartida (`SLAB_ID`), funcionan como **Hormigas Digitales** especialistas (cada una hace 1 o 2 tareas concretas y pasa el relevo).
- **Por fuera (para personas y herramientas estándar):** Se entregan en formatos **100% estándar** (`GGUF` y `safetensors` sin cargadores personalizados, `trust_remote_code=False`) para que puedas usarlas desde tu computadora o desde cualquier herramienta sin instalar nada raro.

---

## 2. Cómo bajarlos (100% Gratis en Hugging Face)

| Modelo / Especialidad | Descarga directa con Ollama (`GGUF` estándar) |
|---|---|
| **GLM-4 9B Stiefel** (Razonamiento general) | `ollama run hf.co/Polydim-Einsof/einsof2-glm4-9b-stiefel-gguf:Q4_K_M` |
| **DeepSeek Prover V2 7B** (Matemática y Lean 4) | `ollama run hf.co/Polydim-Einsof/einsof2-deepseek-prover-v2-stiefel-gguf:Q4_K_M` |
| **Granite 8B Qiskit** (Computación cuántica) | `ollama run hf.co/Polydim-Einsof/einsof2-granite-8b-qiskit-stiefel-gguf:Q4_K_M` |
| **Qwen 3.8 27B Stiefel** (Alta capacidad) | `ollama run hf.co/Polydim-Einsof/einsof2-qwen3.8-27b-stiefel-gguf:Q4_K_M` |

*(También podés descargar los archivos con `git clone https://huggingface.co/Polydim-Einsof/<nombre-repo>` o usar el cuaderno gratuito en Google Colab sin instalar nada en tu PC.)*

---

## 3. Cómo usarlos e invocarlos en cualquier herramienta (16 Harnesses)

### Opción A — Uso directo en 1 comando (Alumnos / Uso simple)
1. Instalar **Ollama** ([ollama.com](https://ollama.com)).
2. Abrir una terminal y ejecutar:
```bash
ollama run hf.co/Polydim-Einsof/einsof2-glm4-9b-stiefel-gguf:Q4_K_M
```

### Opción B — En Claude Code, Codex CLI, Cline, OpenCode, Copilot CLI, Terminal, etc.
1. Verificar tu backend local y generar las configuraciones listas:
```bash
python -m standard_harness.polydim_standard_cli doctor
python -m standard_harness.polydim_standard_cli generate-configs --out ./standard_harness/configs
```
2. Levantar la pasarela universal estándar (sin cargadores personalizados):
```bash
python -m standard_harness.polydim_standard_cli serve --port 11435 --backend http://127.0.0.1:11434
```
3. Conectar tu herramienta favorita:
   - **Claude Code:** `export ANTHROPIC_BASE_URL=http://127.0.0.1:11435` y `export ANTHROPIC_AUTH_TOKEN=polydim-local`
   - **Codex CLI / OpenCode / Cline / Qwen Code / DeepSeek Harness:** usar `http://127.0.0.1:11435/v1` con API key `polydim-local` (ver `standard_harness/configs/`).

### Opción C — Auditar o fusionar tus propios pesos `safetensors` / `GGUF`
```bash
python -m standard_harness.polydim_standard_cli audit-gguf modelo.gguf
python -m standard_harness.polydim_standard_cli audit-safetensors ./mi_modelo/
```
