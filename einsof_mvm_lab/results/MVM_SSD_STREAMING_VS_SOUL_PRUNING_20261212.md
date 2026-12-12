# Ingesta MVM: Qwen 3 235B SSD-Streaming vs. Extracción del «Alma Sola» (Layer Stripping)

- **Fuente:** https://www.noticias3d.com/noticia/101731/qwen-3-235b-pc-32-gb-ram-sin-aceleracion-gpu.html (Noticias3D #101731)
- **Fecha de ingesta:** 2026-12-12
- **Destino:** `MVM` (Micro Vector Model / Hormigas Digitales — `E:\SUITE\einsof_mvm_lab`)
- **Estado:** `ARCHITECTURAL_BLUEPRINT` (métricas fuente provenientes de Noticias3D #101731; aún no se ha ejecutado poda ni benchmark local sobre un checkpoint Qwen 3 235B de 133 GB — Regla 1).

---

## 1. Evidencia Empírica Ingestada (Noticias3D #101731)

- **Modelo:** Qwen 3 235B-A22B (arquitectura Mixture-of-Experts con 235B parámetros totales y hasta 22B activos por paso; la nota original presenta dos erratas tipográficas: `"225B A22B"` y `"235.000 parámetros"`).
- **Cuantización y huella en disco:** Cuantizado a **4 bits**, con un peso total de **133 GB** almacenados en una unidad **SSD**.
- **Hardware anfitrión:** PC doméstico con **32 GB de RAM** y **sin aceleración GPU** (inferencia ejecutada en CPU).
- **Mecanismo utilizado:** Carga selectiva por bloques desde el SSD hacia RAM, activando como máximo **22.000 millones de parámetros** según demanda en cada paso.
- **Rendimiento medido:** **0,38 tokens/segundo** (generar una respuesta de ~500 palabras demora **1 hora o más**).
- **Lectura crítica:** Demuestra que es técnicamente posible superar el muro de VRAM/RAM sin GPU, pero evidencia que arrastrar una carcasa de 133 GB desde SSD bajo decodificación 1D autoregresiva colapsa por cuello de botella I/O y latencia de lectura.

---

## 2. Síntesis Arquitectónica para MVM: «Sacar las Capas que Sobran y Dejar el Alma Sola»

Frente al streaming continuo desde SSD (`133 GB -> 0.38 tok/s`), la doctrina **MVM (Micro Vector Model)** propone realizar **poda quirúrgica offline** para extraer únicamente el núcleo irreductible (*alma*) y sostenerlo residente en RAM/caché L3/SHM sin paginación de disco.

### 2.1 Capas y Estructuras que Sobran (Andamiaje Removible)
1. **Carcasa 1D de lenguaje (`embed_tokens` + `lm_head`, ~150k tokens de vocabulario):** Innecesaria en comunicación interna MVM↔MVM. Dentro del bus PMTP de memoria compartida zero-copy (`PmtpShmBus`, `SLAB_ID` + `slab_token`) y `MathesisDuckVM`, el vocabulario textual 1D solo se requiere en la frontera humana I/O.
2. **Capas Transformer redundantes (Block Influence / ShortGPT / cosine layer-skip):** Bloques intermedios y tardíos cuya transformación angular sobre el estado oculto satisface $1 - \cos(h_\ell, h_{\ell+1}) < \tau$, aportando mínimo cambio semántico a cambio de latencia e I/O lineal.
3. **Expertos MoE dormidos o fuera de dominio:** En lugar de conservar 128 expertos generalistas en SSD, cada hormiga digital especializada (`MVM-01`..`MVM-10`) recolecta frecuencias de enrutamiento sobre su dominio objetivo y descarta los expertos inactivos.
4. **Pesos de relleno conversacional / RLHF boilerplate:** Capacidad paramétrica dedicada a cortesía, formato Markdown prolijo y verborrea 1D, eliminada bajo Economía de Guerra (`save-tokens`).

### 2.2 El «Alma Sola» (Núcleo Irreductible Residente en RAM)
1. **Núcleo geométrico ortonormalizado en la variedad de Stiefel $\mathrm{St}(k, D)$:** Factorización SVD truncada + retracción polar de orden 4 que preserva los subespacios funcionales principales sobre $S^{D-1}$ / $\mathrm{St}(k, D)$ (defecto medido dinámicamente por tensor en silicio; cota teórica $\le 10^{-15}$ en FP64).
2. **Operador determinista Mathesis (`.mth`) en `MathesisDuckVM`:** Ejecución en tiempo real directamente en RAM sin sobrecarga de compilación AOT ni thrashing de SSD.
3. **Composición vía PMTP Zero-Copy (`PmtpShmBus`):** Orquestación en paralelo de múltiples «almas» MVM compactas residentes en RAM/SHM en reemplazo de paginar un monolito de 133 GB desde SSD.

---

## 3. Protocolo Experimental Próximo (Regla 19)

1. Seleccionar un checkpoint open-weight disponible en nodo local/ALADIN o Colab/Kaggle.
2. Medir por capa: *Block Influence* ($1 - \cos(h_\ell, h_{\ell+1})$), frecuencia de activación de expertos MoE y rango efectivo SVD.
3. Podar capas redundantes, expertos dormidos y cabezales 1D internos, proyectando los tensores retenidos sobre $\mathrm{St}(k, D)$ mediante retracción polar orden 4.
4. Auditar huella en RAM, throughput (tok/s o latencia por slab en ms) y exactitud funcional sobre `E:\SUITE\einsof_mvm_lab\progressive_tasks.py` exigiendo **Exit Code 0**.
