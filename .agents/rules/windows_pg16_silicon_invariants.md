# Regla: Invariantes Operativos Windows, Python 3.15, PG16 y PMTP/Stiefel

1. Runtime Python y Driver PostgreSQL 16 (Host Windows):
   - Invocar siempre `python` (`C:\Python315\python.exe`) o `py -3.15` para cargas NumPy/Mathesis/PG16; no usar `py -3` (resuelve a `python3.15t.exe` donde `numpy` C-ABI falla).
   - No importar `psycopg2.extras` (shim `psycopg` 3); usar `cur.execute()` parametrizado con `VALUES` multi-fila o `UNNEST`.

2. PostgreSQL 16 (Dual BM25 y Orden de Índices HNSW + GIN):
   - En PostgreSQL Windows MSVC no existe `pg_search` (`pgrx`); todo buscador híbrido debe exponer ambas rutas (`pg_search` Linux/ALADIN y `tsvector` + Okapi BM25 + RRF en Windows) activadas tras consultar `pg_extension`.
   - En migraciones que agreguen `tsvector` a tablas con índice `HNSW`, poblar `UPDATE ... SET tsv = ... WHERE tsv IS NULL` **antes** de ejecutar `CREATE INDEX ... USING gin`.

3. Contratos PMTP Shared Memory y Gate Fail-Closed Stiefel:
   - En Windows `mmap` con nombre (`PmtpSeqlockBuffer`), retener la referencia del buffer productor mientras el slab deba ser leído por consumidores locales (`seq1 == 0` si se libera prematuramente).
   - Toda función de retracción a `S^{D-1}` / `St(k, D)` debe lanzar `ValueError` ante `NaN`, `Inf` o norma nula (`<= 1e-30`), prohibiéndose rellenos aleatorios silenciosos sobre entradas inválidas.
