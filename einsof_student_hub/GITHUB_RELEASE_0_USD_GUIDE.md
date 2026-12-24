# Guía: Distribuir EINSOF a Alumnos a `$0 USD` (GitHub Release + Ollama + Colab/Kaggle)

## 1. Aclaración honesta: ¿Qué cobra Hugging Face y qué sigue siendo GRATIS?

| Acción | Costo real para el alumno |
|---|---|
| Descargar modelos **públicos** de Hugging Face (`gated=False`) | **$0 USD** (no requiere tarjeta ni plan Pro) |
| Usar **HF Inference API / Serverless Providers / ZeroGPU extra** | **De pago** (o cuota muy baja) |
| Correr **Ollama local** en la PC del alumno | **$0 USD** (100% offline) |
| Correr en **Google Colab / Kaggle `T4` gratuita** | **$0 USD** |
| Descargar **GGUF / adaptadores desde GitHub Releases** | **$0 USD** (sin cuenta HF, límite de 2 GiB por archivo) |

> **Conclusión práctica:** tus alumnos **no tienen que pagar Hugging Face** para probar EINSOF. Para blindarte además contra límites de descarga o cambios comerciales de HF, publicá los modelos chicos (`<= 2 GiB`) en **GitHub Releases** y usá **Ollama local** o el notebook **`colab_kaggle_einsof_zero_dollar.ipynb`**.

---

## 2. Publicar un Release `$0 USD` en GitHub (`<= 2 GiB` por archivo)

1. Prepará los archivos (ejemplo con un GGUF `Q4_K_M` de `~940 MiB` o adaptador LoRA `.safetensors` de `~70–245 MiB`):
   ```powershell
   # Generar checksum SHA-256 verificable
   Get-FileHash .\einsof2-stiefel-1.5b-Q4_K_M.gguf -Algorithm SHA256 | Format-List
   ```
2. Publicar con GitHub CLI (`gh`):
   ```powershell
   gh release create v2026.12-einsof-student `
     .\einsof2-stiefel-1.5b-Q4_K_M.gguf `
     .\modelfiles\Modelfile.einsof2-stiefel-1.5b `
     .\SHA256SUMS.txt `
     --repo AGT1973/POLYDIM_EinSof `
     --title "EINSOF Student Pack $0 USD (GGUF + Ollama Modelfiles)" `
     --notes "Modelos cuantizados y Modelfiles para ejecución 100% offline con Ollama ($0 USD, sin cuenta Hugging Face). Verificar SHA-256 antes de cargar."
   ```
3. **¿Qué pasa si un modelo pesa más de `2 GiB`** (por ejemplo `8B` `Q4_K_M` `~4.9 GiB`)?
   - **Opción A (recomendada):** partirlo con `split` (o `7z -v1900m`) en partes `< 2 GiB` y adjuntar un `.bat`/`.sh` que las una y verifique `SHA-256`.
   - **Opción B:** subirlo a **Zenodo** (hasta `50 GB` gratis por dataset con DOI permanente) o a un **Dataset público de Kaggle** (`20 GB+` gratis).
   - **Opción C:** dejarlo como safetensors público en Hugging Face solo para descarga hacia Colab/Kaggle (sigue siendo `$0 USD`).

---

## 3. Instrucciones de 1 paso para el alumno (Ollama 100% Offline)

1. Instalar [Ollama](https://ollama.com/download) (gratis).
2. Descargar `einsof2-stiefel-1.5b-Q4_K_M.gguf` y `Modelfile.einsof2-stiefel-1.5b` desde el GitHub Release (misma carpeta).
3. Ejecutar en esa carpeta:
   ```bash
   ollama create einsof2-stiefel-1.5b -f Modelfile.einsof2-stiefel-1.5b
   ollama run einsof2-stiefel-1.5b
   ```
   *(Sin internet después de descargar, sin cuenta HF, sin API keys, `$0 USD`.)*

Si la PC del alumno no tiene suficiente RAM/GPU, abrir **`colab_kaggle_einsof_zero_dollar.ipynb`** en Google Colab o Kaggle (`T4` gratuita) y correr las celdas en orden.

---

## 4. Repositorios públicos verificados hoy (`2026-12-23`, todos `gated=False`)

> No referenciar los 14 repositorios privatizados/deprecados (por ejemplo `einsof2-qlora-dual-t4-adapter` o `einsof2-qwen2.5-1.5b-stiefel-gguf`).

- `Polydim-Einsof/Hermes-3-Llama-3.1-8B-PMTP-Einsof-Merged` (`trust_remote_code=False`, recomendado en Colab/Kaggle T4)
- `Polydim-Einsof/einsof2-glm4-9b-stiefel-gguf`
- `Polydim-Einsof/einsof2-deepseek-prover-v2-stiefel-gguf`
- `Polydim-Einsof/einsof2-granite-8b-qiskit-stiefel-gguf`
- `Polydim-Einsof/einsof2-eurollm-9b-stiefel-gguf`
- `Polydim-Einsof/einsof2-gemma4-31b-stiefel-gguf`

---

## 5. Espejos gratuitos adicionales (sin costo para alumnos)

| Espejo | Límite gratis | Ventaja principal |
|---|---|---|
| **GitHub Releases** | `2 GiB`/archivo, descargas ilimitadas | URL directa HTTPS, sin login |
| **Zenodo** | `50 GB`/registro | DOI académico permanente |
| **Kaggle Datasets** | `20 GB+` | Montaje instantáneo en notebooks Kaggle `2× T4` |
| **Ollama local** | RAM/disco del alumno | 100% offline, cero cuotas |
| **Google Colab / Kaggle** | GPU `T4` gratuita | Cero hardware local requerido |
