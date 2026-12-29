# KAG, GraphRAG Relacional, BM25+RRF Consciente de Hardware y Puente ABBEL <-> Mathesis

**Fecha:** 2026-12-02  
**Ecosistema:** POLYDIM-EINSOF (`E:\POLYDIM_EINSOF` / `E:\SUITE`)  
**Base de Datos:** PostgreSQL 16.4 (`polydim_vec_db`, `pgvector 0.8.7`)

---

## 1. Motor Dual BM25 + HNSW + RRF Consciente de Hardware (`tools/hybrid_bm25_rrf.py`)

En Windows nativo (`PostgreSQL 16.4, compiled by Visual C++ build 1940, 64-bit`), la extensión ParadeDB `pg_search` no existe en binario ni compila porque depende de **`pgrx` (Rust)**, que no soporta target nativo de Windows. En lugar de degradar a un único camino, [`hybrid_bm25_rrf.py`](file:///e:/POLYDIM_EINSOF/tools/hybrid_bm25_rrf.py) implementa **ambas funciones** y activa automáticamente la correspondiente tras inspeccionar SO y `pg_extension` mediante `detect_retrieval_hardware(conn)`:

| Ruta / Función | Cuándo se activa automáticamente | Mecánica interna |
| :--- | :--- | :--- |
| `search_bm25_rrf_pg_search` | Nodos **Linux / Debian / Docker / ALADIN** (`192.168.100.21`) con extensión `pg_search` + `vector` instalada. | Consulta SQL única CTE combinando `paradedb.score(...)` (`@@@ paradedb.parse(...)`) + HNSW `<=>` + `FULL OUTER JOIN` RRF `1 / (k_rrf + rank)`. Rechaza ejecución (*fail-closed*) si falta `pg_search`. |
| `search_bm25_rrf_windows_hybrid` | Nodos **Windows PG 16.4** sin `pg_search`. | HNSW `vector_cosine_ops` + FTS nativo PG16 (`tsvector`/`GIN` + `websearch_to_tsquery` + `ts_rank_cd` + `ILIKE` literal) + re-puntuación **Okapi BM25** ($k_1 = 1.5, b = 0.75$) + fusión **RRF** + compuerta de certeza/abstención Jev+RAG. |

El punto de entrada único `hybrid_search_auto(...)` selecciona el backend según el hardware real sin intervención manual.

---

## 2. Por qué KAG y GraphRAG Relacional Potencian la Vectorización y el Espacio Latente $S^{D-1}$

Un índice HNSW plano por fragmentos aislados (`chunks`) sufre tres limitaciones estructurales:
1. **Desconexión causal:** Dos cláusulas, teoremas o incidentes pueden estar unidos por una dependencia lógica fuerte (`DEPENDS_ON`, `MITIGATES`, `IMPLEMENTS`, `VERIFIES`) pero tener similitud coseno baja si emplean vocabulario distinto.
2. **Pérdida de sujeto en chunking (desambiguación):** Un fragmento recortado sin título, dominio ni entidades vecinas produce un vector ambiguo al proyectarse al espacio latente.
3. **Ausencia de jerarquía:** Buscar directamente entre miles de chunks sin pasar por macro-comunidades multiplica colisiones semánticas y ruido en recuperación multi-hop.

### Arquitectura de Enriquecimiento Implementada ([`kag_graphrag_latent_enricher.py`](file:///e:/POLYDIM_EINSOF/tools/kag_graphrag_latent_enricher.py))

1. **Proyección preservadora de localidad sobre $S^{D-1}$ (`text_to_locality_stiefel`):**  
   Reemplaza proyecciones pseudoaleatorias basadas únicamente en semilla SHA-256 (que hacían ortogonales textos con vocabulario compartido) por hashing multi-escala CountSketch/JL de unigramas y bigramas normalizado mediante `mathesis_norm` (Neumaier/AVX+FMA3) con defecto $\le 2.22 \times 10^{-16}$.
2. **Índice léxico `tsvector` + `GIN` (`idx_pv2027_vec_tsv`) y cobertura del 100% en `polydim_v2027_vectors`:**  
   Rellena las filas con `embedding IS NULL` (1536-D) y `embedding_768 IS NULL` (768-D).
3. **Aristas causales/lógicas KAG (`polydim_v2027_graph_edges`):**  
   Extrae relaciones tipadas (`MITIGATES`, `IMPLEMENTS`, `VERIFIES`, `GOVERNED_BY`, `DERIVES_FROM`) entre nodos y anclas de dominio, sumándose a las aristas topológicas existentes y respetando `chk_pv2027_no_self_loop`.
4. **Embeddings de nodo conscientes de vecindario vía Mathesis (`kag_neighborhood_retract`):**  
   Para cada nodo en `polydim_v2027_graph_nodes`, combina su vector propio $\mathbf{v}_i \in S^{1535}$ con el baricentro ponderado de sus vecinos en el grafo mediante `mathesis_run` (código máquina AVX+FMA3) y retracción esférica exacta.
5. **Centroides geodésicos de Karcher por comunidad (`compute_stiefel_karcher_centroid`):**  
   Calcula la media esférica de Fréchet/Karcher en $S^{1535}$ para las 6 comunidades en `polydim_v2027_graph_communities`, activando el índice HNSW de comunidades (`idx_pv2027_gc_hnsw`).
6. **Navegación jerárquica explicable (`kag_graph_latent_search`):**  
   Enruta **Comunidad $\to$ Nodos (BM25 + HNSW + RRF) $\to$ Subgrafo causal multi-hop (`1..hops`) $\to$ Compuerta de certeza/abstención**, devolviendo la traza arista por arista.

---

## 3. Entradas y Salidas del Patrón ABBEL (UC Berkeley) hacia Mathesis ([`abbel_mathesis_bridge.py`](file:///e:/POLYDIM_EINSOF/tools/abbel_mathesis_bridge.py))

**ABBEL** (*Acting through Belief Bottlenecks Expressed in Language*, UC Berkeley/BAIR) mantiene un estado compacto de creencia en lenguaje natural (*prior belief* + nueva observación $\to$ *posterior belief* $\to$ acción). Por contraste, **Mathesis** opera en el sustrato continuo $S^{D-1}$ / $\mathrm{St}(k, D)$ en código máquina nativo (`mthc.py`, `mathesis2python.py`, `PmtpSeqlockBuffer`), evitando el colapso de tokens 1D en su núcleo.

El puente bidireccional implementa explícitamente ambas direcciones:

1. **Entrada (`ABBEL -> Mathesis`, `abbel_belief_to_mathesis`):**
   - **Recibe:** `prior_belief_text` (o `prior_vec`), `observation_text` y parámetros de contracción $(\alpha, \gamma)$.
   - **Ejecuta:** Proyección preservadora de localidad a $S^{1535}$, síntesis dialéctica de Lyapunov $\mathbf{b}_t = \mathrm{Retract}_{S^{D-1}}(\alpha\,\mathbf{b}_{t-1} + \gamma\,\mathbf{o}_t)$ vía `mathesis_run` (AVX+FMA3) y publicación opcional zero-copy en `PmtpSeqlockBuffer` (`mathesis_publish_seqlock`).
   - **Entrega a Mathesis:** Tensor continuo unitario FP64 en RAM compartida (`slab_tag`) con defecto $\le 10^{-15}$.

2. **Salida (`Mathesis -> ABBEL`, `mathesis_to_abbel_posterior`):**
   - **Recibe:** `posterior_vec` (o `slab_tag` leído vía `mathesis_read_seqlock`) y `query_hint`.
   - **Verifica:** Invariante esférica/Stiefel (`stiefel_defect <= 1e-15`).
   - **Ejecuta:** Navegación jerárquica `kag_graph_latent_search` anclada en el tensor continuo $\mathbf{b}_t$ sobre PostgreSQL 16 (`polydim_v2027_graph_communities` $\to$ `polydim_v2027_graph_nodes` $\to$ `polydim_v2027_graph_edges`).
   - **Entrega a ABBEL:** Un cuello de botella compacto y auditable (`posterior_belief_summary`, `causal_trace`, `supporting_nodes`, `abstained`, `stiefel_defect`), con abstención obligatoria si no se supera la compuerta de certeza.

---

## 4. Evidencia Verificada en Silicio (PostgreSQL 16.4 + Mathesis AVX/FMA3 + Control X)

Ejecución real contra `polydim_vec_db`:
- `polydim_v2027_vectors`: **`10,395 / 10,395`** filas con `embedding` (1536-D), `embedding_768` (768-D) y `tsv` indexado en `GIN`.
- `polydim_v2027_graph_nodes`: **`6,446 / 6,446`** nodos con `community_id`, `tsv` (`GIN`) y `embedding` consciente de vecindario vía `mathesis_run` (defecto máximo `<= 2.220446049250313e-16`).
- `polydim_v2027_graph_edges`: **`+2,912`** aristas causales/lógicas KAG agregadas (`GOVERNED_BY`: `1137`, `IMPLEMENTS`: `971`, `VERIFIES`: `414`, `DERIVES_FROM`: `340`, además de las topológicas preexistentes).
- `polydim_v2027_graph_communities`: **`6 / 6`** comunidades con centroide geodésico de Karcher en $S^{1535}$.
- Suite [test_bm25_kag_abbel_mathesis.py](file:///e:/POLYDIM_EINSOF/tests/test_bm25_kag_abbel_mathesis.py): **`5 passed in 39.38s`**, incluyendo activación dual Linux `pg_search` / Windows híbrido, round-trip `PmtpSeqlockBuffer` ABBEL $\leftrightarrow$ Mathesis y falsación negativa Popperiana Control X (`abstained=True` ante ruido gaussiano ortogonal y `ValueError` ante `NaN`/cero).

---

## Invariantes Endurecidos Verificados (Piezas 9 y 10 — Post-Auditoría `911455d`)

- **Atomicidad y Seguridad SQL:** todas las escrituras compuestas operan con `SAVEPOINT` + `ROLLBACK TO SAVEPOINT`; búsquedas `LIKE` usan `ESCAPE` explícito y se prohíben vectores sintéticos basados en `hashlib`/`sha256` en lugar de *embedders* reales.
- **Estabilidad Numérica y Recuperación Híbrida (`tools/hybrid_bm25_rrf.py`):** normalización escalada `(x / max_abs) / scaled_norm` (acumulador Neumaier), verificación `cos is None` + `math.isfinite`, desempate determinista por `doc_id` en `fuse_rrf` y manejo seguro del *cut-locus* geodésico.
- **Higiene GraphRAG y Perímetro HTTP (`tools/kag_graphrag_latent_enricher.py`, `tools/migrate_markdown_to_graphrag.py`, `tools/brain_hygiene_7d.py`):** descarte de líneas `> 4096` chars y tokens `> 128` chars (o `> 48` sin `_`) antes de insertar en `VARCHAR(512)`; serialización `:.17g` consciente de cota FP32 en PG16; `ProxyHandler({})`, bloqueo de redirecciones 3xx, tope de lectura `64 KB` y borrado seguro *copy-verify-SHA256-delete* con *journal*.
- **Cobertura AST Tier-1:** `audit_zero_trust_ast.py` audita los 24 módulos en `tools/*.py` (`0` `eval`/`exec`/`shell=True`/evasión `ctypes` o `sys.modules`).
