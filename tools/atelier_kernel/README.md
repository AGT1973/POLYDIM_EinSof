# ⚡ ATELIER Native Silicon Kernels — Variedad de Stiefel $\text{St}(k, D)$
> **Sub-ecosistema de Aceleración en Silicio de POLYDIM SUITE**  
> **Director de Investigación:** Ariel García Traba — Independent Research / POLYDIM-EinsofOS  
> **Licencia:** MIT  

---

## 🏛️ Protocolo Tripartito de Ejecutables (Estándar 2030)
Para garantizar soberanía computacional, cero cajas negras y erradicación total de conflictos con Windows Defender o Gatekeeper:

### 1. 📖 Código Fuente Abierto y Auditable
* **C++20 ISO Nativo (`atelier_stiefel.cpp` + `atelier_abi.hpp`):** Retracción polar **QDWH** (Nakatsukasa, Bai & Gygi 2010) como solver primario + fallback determinista **MGS-2**, acumulador Neumaier, gate pre-iteración escala-relativo de rango completo ($\tau = 10\,\epsilon_{\text{mach}}\,\max(D,k)\,\max(\max_j |R_{jj}|, \|Z_{\text{scaled}}\|_F)$), streaming `SipHash-2-4` MAC64 sin copia de payload, tope anti-OOM `PMTP_MAX_SLAB_ELEMS = 2^26` (512 MiB) y dump POSIX `0600`.
* **Rust Soberano (`atelier_stiefel.rs`):** Implementación en Rust puro (`std` nativo, cero dependencias `Cargo.lock` externas) con **Newton-Schulz Frobenius** + gate pre-iteración escala-relativo de rango completo + fallback **MGS-2**, tope anti-OOM `PMTP_MAX_SLAB_ELEMS = 2^26` (paridad C++) y fail-closed para `PMTP_SHM_KEY > 512 B`.

### 2. 🛠️ Instrucciones de Compilación Local Endurecida
* **Windows (script automático con `vswhere.exe` y hardening completo):**
  ```cmd
  build.bat
  ```
* **Rust (Windows / Linux / macOS, con `overflow-checks=yes` y `-D warnings`):**
  ```bash
  rustc -O -C overflow-checks=yes -D warnings atelier_stiefel.rs -o atelier_stiefel_rs
  ```
* **C++20 (MSVC x64 con hardening):**
  ```cmd
  cl.exe /nologo /std:c++20 /O2 /arch:AVX /EHsc /utf-8 /GS /guard:cf /sdl /W4 atelier_stiefel.cpp /Fe:atelier_stiefel_cpp.exe /link /DYNAMICBASE /NXCOMPAT /GUARD:CF
  ```
* **C++20 (Linux / macOS, `g++` o `clang++` con hardening):**
  ```bash
  g++ -std=c++20 -O2 -Wall -Wextra -Werror -fstack-protector-strong -D_FORTIFY_SOURCE=2 atelier_stiefel.cpp -o atelier_stiefel_cpp -lrt
  # macOS (sin -lrt):
  clang++ -std=c++20 -O2 -Wall -Wextra -Werror -fstack-protector-strong atelier_stiefel.cpp -o atelier_stiefel_cpp
  ```

### 3. 📦 Binarios y Flags Adversariales de Verificación
Los ejecutables aceptan `[D] [k]` (por defecto $D=1024, k=16$) y las siguientes banderas fail-closed:
* `--stress-collinear` (alias `--stress-rank-deficient`): construye matriz con `col 1 == -col 0` → **debe terminar con `Exit Code 1`**.
* `--stress-extreme-scale` (C++): escala $10^{160}$ para verificar invarianza de escala sin overflow.
* `--stress-nullspace-v` (Rust): matriz rango completo ortogonal a $[1,\dots,1]^T$.
* `--dump-slab-file <ruta>`: vuelca cabecera ABI 64B + payload FP64 (permisos `0600` en POSIX).

```text
(ExitCode=0, Latency=XX.Xus, NormErr=X.XXe-16, D=1024, k=16, Checks=4/4)
SLAB_ID: ATELIER_STIEFEL_SHM | MANIFOLD: St(k, D) | SHM: Local\PMTP_ATELIER_SLAB
```
* **Defecto de Isometría:** $\|\mathbf{W}^T \mathbf{W} - \mathbf{I}_k\|_\infty \le 10^{-15}$ (`TIER_STIEFEL_FLOOR_15` / `TIER_MACHINE_EPS_16` / `TIER_SUB_EPSILON_17`).
* **Latencia:** en el orden de microsegundos ($\mu\text{s}$).
