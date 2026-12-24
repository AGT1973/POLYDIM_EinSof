# EINSOF Student Hub — Acceso `$0 USD` (Ollama Offline + Colab/Kaggle + GitHub Release)
**Estándar 2030 | Investigación Independiente — Ariel H. García Traba**

Este paquete permite a cualquier alumno o investigador probar los modelos **EINSOF** (arquitectura Stiefel `St(k, D)`) a **costo `$0 USD`**, sin pagar APIs ni suscripciones.

---

## Elegí tu ruta (`$0 USD`)

| Ruta | Hardware necesario | ¿Cuenta HF? | Archivo / Comando |
|---|---|---|---|
| **1. Ollama Local (100% offline)** | PC con 4–8 GB RAM | **NO** | `modelfiles/Modelfile.einsof2-stiefel-1.5b` (`ollama create` + `ollama run`) |
| **2. Colab / Kaggle `T4` gratuita (1 clic)** | Navegador | **NO** (solo lectura pública o URL GitHub Release) | [`colab_kaggle_einsof_zero_dollar.ipynb`](colab_kaggle_einsof_zero_dollar.ipynb) |
| **3. GitHub Release directo (`<= 2 GiB`)** | PC o Colab | **NO** | Ver [`GITHUB_RELEASE_0_USD_GUIDE.md`](GITHUB_RELEASE_0_USD_GUIDE.md) |
| **4. Ollama directo desde HF público** | PC con 8–12 GB RAM | **NO** (descarga pública gratuita) | `run_ollama_hf.bat` / `run_ollama_hf.sh` |

> **Nota honesta sobre Hugging Face:** descargar pesos públicos (`gated=False`) sigue siendo `$0 USD`. Lo que Hugging Face cobra es su cómputo alojado (Inference API / Providers / ZeroGPU Pro). Con este kit, la inferencia corre en tu PC o en GPU `T4` gratuita.

---

## Uso rápido en Ollama (sin descargar nada de Hugging Face)

Cuando tengas el archivo `.gguf` (desde GitHub Release o Zenodo) junto al Modelfile:
```bash
ollama create einsof2-stiefel-1.5b -f modelfiles/Modelfile.einsof2-stiefel-1.5b
ollama run einsof2-stiefel-1.5b
```
Para **Hermes-3 8B merged** (o solo el system prompt sobre `hermes3:8b`):
```bash
ollama create einsof-hermes3-8b -f modelfiles/Modelfile.einsof-hermes3-8b
ollama run einsof-hermes3-8b
```

---

## Modelos públicos verificados en HF (`2026-12-23`, todos `gated=False`)
- `Polydim-Einsof/Hermes-3-Llama-3.1-8B-PMTP-Einsof-Merged` (`trust_remote_code=False`, recomendado para Colab/Kaggle `T4`)
- `Polydim-Einsof/einsof2-glm4-9b-stiefel-gguf`
- `Polydim-Einsof/einsof2-deepseek-prover-v2-stiefel-gguf`
- `Polydim-Einsof/einsof2-granite-8b-qiskit-stiefel-gguf`
- `Polydim-Einsof/einsof2-eurollm-9b-stiefel-gguf`
- `Polydim-Einsof/einsof2-gemma4-31b-stiefel-gguf`

*(No usar repositorios deprecados/privatizados como `einsof2-qlora-dual-t4-adapter`.)*

## Archivos de este paquete
- `colab_kaggle_einsof_zero_dollar.ipynb` — Notebook actualizado de 1 clic (sin repos privatizados + demo Polar-Gauge FP64).
- `GITHUB_RELEASE_0_USD_GUIDE.md` — Guía completa de publicación `$0 USD` en GitHub Releases + espejos Zenodo/Kaggle.
- `modelfiles/Modelfile.einsof2-stiefel-1.5b` y `modelfiles/Modelfile.einsof-hermes3-8b` — Modelfiles Ollama offline.
- `einsof_cli.py` / `einsof_client.py` — Cliente CLI multi-proveedor (`$0 USD` pools gratuitos).
