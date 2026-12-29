#!/usr/bin/env python3
"""Motor Soberano 1.5B CPU: Testigo de Silicio FP64 + Proyeccion Residual Stiefel + Jurado Atomico NLI.

Supera de forma arquitectonica, general y honesta ($0 USD, sin hardcodear respuestas) dos limites
clasicos de los modelos 1.5B cuando se usan desnudos en 1D:
  1) Alucinacion algebraica/conceptual (p.ej. confundir I_k con matriz de unos J_k o usar /api/generate
     sin plantilla ChatML): resuelto ejecutando primero un Testigo Numerico FP64 en silicio +
     recuperacion de axiomas canonicos en doble espacio vectorial (768-D + 384-D) + /api/chat +
     compuerta simbolica de invariantes con reparacion/jurado 1.5B.
  2) Ceguera de contradiccion bilingue multicláusula y alucinacion de entidades ausentes (p.ej. inventar
     URLs por repeat_penalty alto): resuelto mediante descomposicion en proposiciones atomicas,
     alineacion vectorial dual + anclas lexicas, proyeccion residual de Gram-Schmidt ortogonal a la
     entidad (P_e^perp v) sobre base de estados Stiefel St(3, D), JSON causal CoT-first (razonamiento
     antes del veredicto), guardia anti-fuga de span y sintesis closed-world.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

PRIMARY_EMBED = "nomic-embed-text:latest"   # 768-D
SECONDARY_EMBED = "all-minilm:latest"       # 384-D
CORE_MODEL = "einsof2-stiefel:1.5b-q8"
AUDITOR_MODEL = "gandalf-persona-v7:1.5b-q8"
ROUTER_MODEL = "mvm-dispatcher:1.5b-q4"

CANONICAL_AXIOMS: List[Dict[str, str]] = [
    {
        "id": "AX-01",
        "topic": "Matriz identidad I_k vs matriz de unos J_k",
        "axiom": (
            "La matriz identidad I_k de dimension k x k tiene entradas delta_ij: exactamente 1.0 en la "
            "diagonal principal (i = j) y exactamente 0.0 fuera de la diagonal (i != j). NO es una matriz "
            "de todos unos (esa es J_k = 1*1^T, cuyo defecto respecto de I_k para k>=2 es ||J_k - I_k||_F = sqrt(k*(k-1)) > 0)."
        ),
    },
    {
        "id": "AX-02",
        "topic": "Variedad de Stiefel St(k, D) y dimensiones W^T W vs W W^T",
        "axiom": (
            "St(k, D) = {W en R^(D x k) : W^T W = I_k} con 1 <= k <= D. El producto W^T W tiene dimension k x k. "
            "Cuando k < D, W^T W = I_k garantiza columnas ortonormales, pero W W^T (de dimension D x D) NO es I_D, "
            "sino el proyector ortogonal de rango k sobre el subespacio generado por las columnas de W."
        ),
    },
    {
        "id": "AX-03",
        "topic": "Que garantiza y que NO garantiza ||W^T W - I_k||_F <= 1e-15",
        "axiom": (
            "La cota ||W^T W - I_k||_F <= 1e-15 SÍ garantiza ortonormalidad geometrica/numerica en FP64 de las k "
            "columnas de W (cada columna tiene norma L2 igual a 1 y producto interno mutuo 0 a precision de maquina). "
            "NO garantiza verdad factual o semantica del texto, ausencia de alucinaciones, ni que W W^T = I_D si k < D: "
            "dos afirmaciones falsas tambien pueden proyectarse a vectores ortonormales con defecto <= 1e-15."
        ),
    },
    {
        "id": "AX-04",
        "topic": "Retraccion polar de orden 4 (Newton-Schulz / Halley) en St(k, D)",
        "axiom": (
            "Tras normalizar espectralmente W_0 para que ||W_0||_2 <= 1, la iteracion polinomica de orden 4 "
            "W_{t+1} = W_t * ((15/8)*I_k - (5/4)*G_t + (3/8)*G_t^2) con G_t = W_t^T W_t converge cuarticamente "
            "O(||G_t - I_k||^4) al factor polar ortonormal sin inversiones matriciales en el bucle."
        ),
    },
    {
        "id": "AX-05",
        "topic": "Suma compensada de Neumaier en IEEE-754 FP64",
        "axiom": (
            "El acumulador de Neumaier rastrea el error de redondeo tanto cuando |total| >= |x| como cuando |x| > |total|, "
            "evitando la cancelacion catastrofica de Kahan clasico y de sum() ingenuo (ej: [1.0, 1e16, -1e16] da 1.0 en Neumaier y 0.0 en suma ingenua)."
        ),
    },
    {
        "id": "AX-06",
        "topic": "Similitud coseno, anisotropia e inversiones de estado",
        "axiom": (
            "Un coseno alto en un solo modelo de embeddings NO certifica equivalencia logica ni verdad factual: "
            "debido a la anisotropia del cono vectorial y al vocabulario compartido, 'arXiv awaiting endorsement' y "
            "'arXiv already endorsed' tienen coseno alto pese a ser estados opuestos. Se requiere doble espacio "
            "(768-D + 384-D) y verificacion de polaridad/estado por clausula."
        ),
    },
    {
        "id": "AX-07",
        "topic": "Cociente de Grassmann Gr(k, D) = St(k, D) / O(k)",
        "axiom": (
            "Dos marcos ortonormales W_1, W_2 en St(k, D) representan el mismo subespacio en Gr(k, D) si y solo si "
            "existe R en O(k) tal que W_2 = W_1 R, equivalentemente W_1 W_1^T = W_2 W_2^T."
        ),
    },
    {
        "id": "AX-08",
        "topic": "Protocolo PMTP Zero-Copy vs colapso 1D de tokens",
        "axiom": (
            "Serializar tensores continuos FP64 como texto 1D desperdicia tokens e introduce truncamiento decimal; "
            "PMTP persiste tensores binarios exactos (.npz / memoria compartida / puerto 9999) y expone al canal de texto "
            "unicamente SLAB_ID, SHA-256 y defectos dinamicos medidos."
        ),
    },
]

STATE_ANCHORS: List[str] = [
    # Eje 0: COMPLETADO / APROBADO / ACTIVO
    "APPROVED endorsed accepted active running completed passed published verified aprobado endosado aceptado activo corriendo completado exitoso publicado verificado pagada",
    # Eje 1: PENDIENTE / EN ESPERA / EN REVISION
    "awaiting moderation awaiting endorsement pending waiting in review in progress esperando moderación pendiente de entrega pendiente en espera en revisión en curso",
    # Eje 2: FALLIDO / BLOQUEADO / RECHAZADO
    "FAILED BLOCKED rejected error crashed denied cancelled fallido bloqueado rechazado denegado caído error cancelado insuficiente",
]

STATE_LABELS = ("COMPLETADO", "PENDIENTE", "FALLIDO")

_STOPWORDS = {
    "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al",
    "en", "con", "por", "para", "sin", "sobre", "entre", "hasta", "desde",
    "y", "e", "o", "u", "pero", "sino", "que", "como", "esta", "está", "estan",
    "están", "fue", "fueron", "es", "son", "ser", "sigue", "ya", "aun", "aún",
    "no", "si", "sí", "se", "su", "sus", "the", "a", "an", "in", "on", "at",
    "of", "for", "to", "with", "by", "from", "is", "are", "was", "were", "be",
    "been", "has", "have", "had", "and", "or", "but", "still", "already",
}

_LEX_COMPLETED = re.compile(
    r"\b(?:approved|aprobado|aprobada|ya\s+endosado|already\s+endorsed|\bendorsed\b|"
    r"accepted|aceptado|aceptada|completado|completed|succeeded|exitoso|exitosa|"
    r"activo|active|corriendo|running|pagada|pagado|paid|ya\s+aprob[oó])\b",
    re.IGNORECASE,
)
_LEX_PENDING = re.compile(
    r"\b(?:awaiting|esperando|pending|pendiente|waiting|en\s+espera|en\s+revisi[oó]n|"
    r"in\s+review|in\s+progress|en\s+curso|requires\s+endorsement)\b|⏳",
    re.IGNORECASE,
)
_LEX_FAILED = re.compile(
    r"\b(?:failed|fallido|fall[oó]|blocked|bloqueado|bloqueada|rejected|rechazado|"
    r"rechazada|denied|denegado|crashed|ca[ií]do|error)\b",
    re.IGNORECASE,
)


def post_ollama(ollama_url: str, path: str, payload: Dict[str, Any], timeout_s: float = 120.0) -> Dict[str, Any]:
    from talos_tap._security import MAX_HTTP_RESPONSE_BYTES, build_no_redirect_opener, _parse_origin

    scheme, host, port, _ = _parse_origin(ollama_url, allow_root_path=True)
    if not path.startswith("/"):
        raise ValueError(f"Ollama path must start with '/': {path!r}")
    base = f"{scheme}://{host}" if (scheme == "http" and port == 80) or (scheme == "https" and port == 443) else f"{scheme}://{host}:{port}"
    req = urllib.request.Request(
        f"{base}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = build_no_redirect_opener()
    with opener.open(req, timeout=timeout_s) as resp:
        data = resp.read(MAX_HTTP_RESPONSE_BYTES + 1)
        if len(data) > MAX_HTTP_RESPONSE_BYTES:
            raise ValueError(f"Ollama HTTP response exceeded {MAX_HTTP_RESPONSE_BYTES} bytes")
        return json.loads(data.decode("utf-8", errors="replace"))


def chat_ollama(
    ollama_url: str,
    model: str,
    system_msg: str,
    user_msg: str,
    temperature: float = 0.0,
    repeat_penalty: float = 1.03,
    num_predict: int = 280,
    num_ctx: int = 2048,
    keep_alive: str = "2m",
    timeout_s: float = 120.0,
) -> Dict[str, Any]:
    """Invoca /api/chat respetando las plantillas ChatML (.Messages) de Qwen2.5/EINSOF-II."""
    t0 = time.perf_counter()
    resp = post_ollama(
        ollama_url,
        "/api/chat",
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": user_msg},
            ],
            "stream": False,
            "keep_alive": keep_alive,
            "options": {
                "temperature": float(temperature),
                "repeat_penalty": float(repeat_penalty),
                "num_predict": int(num_predict),
                "num_ctx": int(num_ctx),
            },
        },
        timeout_s=timeout_s,
    )
    msg = resp.get("message") or {}
    text = str(msg.get("content") or resp.get("response") or "").strip()
    done_reason = str(resp.get("done_reason") or "stop")
    return {
        "model": model,
        "text": text,
        "done_reason": done_reason,
        "prompt_tokens": int(resp.get("prompt_eval_count") or 0),
        "eval_tokens": int(resp.get("eval_count") or 0),
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }


def embed_batch(ollama_url: str, model: str, texts: List[str], timeout_s: float = 90.0) -> np.ndarray:
    resp = post_ollama(ollama_url, "/api/embed", {"model": model, "input": texts}, timeout_s=timeout_s)
    mat = np.asarray(resp["embeddings"], dtype=np.float64)
    if not np.all(np.isfinite(mat)):
        raise ValueError(f"Embeddings no finitos devueltos por {model}")
    return mat


def neumaier_sum(vals: List[float]) -> float:
    total = 0.0
    comp = 0.0
    for x in vals:
        t = total + x
        if abs(total) >= abs(x):
            comp += (total - t) + x
        else:
            comp += (x - t) + total
        total = t
    return total + comp


def l2_norm_fp64(v: np.ndarray) -> float:
    return math.sqrt(max(0.0, neumaier_sum([float(x) * float(x) for x in v])))


def unit_fp64(v: np.ndarray) -> np.ndarray:
    n = l2_norm_fp64(v)
    return (v / n) if n > 1e-15 else np.zeros_like(v, dtype=np.float64)


def cosine_fp64(a: np.ndarray, b: np.ndarray) -> float:
    na = l2_norm_fp64(a)
    nb = l2_norm_fp64(b)
    if na == 0.0 or nb == 0.0:
        return 0.0
    dot = neumaier_sum([float(x) * float(y) for x, y in zip(a, b)])
    return float(max(-1.0, min(1.0, dot / (na * nb))))


def stiefel_polar_order4(X: np.ndarray, max_iter: int = 24, tol: float = 1e-15) -> Tuple[np.ndarray, float, int]:
    """Retraccion polar de orden 4 (Newton-Schulz) en FP64 sobre St(k, D) con chequeos fail-closed."""
    W = np.asarray(X, dtype=np.float64)
    if W.ndim != 2:
        raise ValueError(f"Se esperaba matriz 2D (D, k), recibido {W.shape}")
    if not np.all(np.isfinite(W)):
        raise ValueError("NaN/Inf detectado en matriz de entrada Stiefel")
    d, k = W.shape
    if k <= 0 or d < k:
        raise ValueError(f"Forma Stiefel invalida ({d}, {k}): requiere D >= k > 0")
    s = np.linalg.svd(W, compute_uv=False)
    if s[-1] <= 1e-12 * max(1.0, float(s[0])):
        raise ValueError(f"Matriz rango-deficiente (sigma_min={s[-1]:.3e}, sigma_max={s[0]:.3e})")
    W = W / float(s[0])
    I_k = np.eye(k, dtype=np.float64)
    defect = float(np.linalg.norm(W.T @ W - I_k, ord="fro"))
    iters = 0
    for it in range(1, max_iter + 1):
        iters = it
        G = W.T @ W
        W_next = W @ ((15.0 / 8.0) * I_k - (5.0 / 4.0) * G + (3.0 / 8.0) * (G @ G))
        if not np.all(np.isfinite(W_next)):
            break
        W = W_next
        defect = float(np.linalg.norm(W.T @ W - I_k, ord="fro"))
        if defect <= tol:
            break
    if not np.all(np.isfinite(W)) or defect > 1e-12:
        U, _, Vt = np.linalg.svd(X.astype(np.float64), full_matrices=False)
        W = U @ Vt
        defect = float(np.linalg.norm(W.T @ W - I_k, ord="fro"))
    return W, defect, iters


# ==============================================================================
# SOLUCION LIMITE 1: Testigo Numerico FP64 en Silicio + Axiomas Dual-Vector + Gate
# ==============================================================================

def execute_live_math_probe() -> Dict[str, Any]:
    """Ejecuta en silicio FP64 invariantes reales antes de que el 1.5B redacte."""
    rng = np.random.default_rng(1973)
    X_probe = rng.standard_normal((8, 2))
    W_probe, def_probe, it_probe = stiefel_polar_order4(X_probe)
    I_2 = np.eye(2, dtype=np.float64)
    J_2 = np.ones((2, 2), dtype=np.float64)
    diff_J_vs_I = float(np.linalg.norm(J_2 - I_2, ord="fro"))
    diff_WWt_vs_ID = float(np.linalg.norm(W_probe @ W_probe.T - np.eye(8, dtype=np.float64), ord="fro"))

    cancel_seq = [1.0, 1e16, -1e16]
    neumaier_val = neumaier_sum(cancel_seq)
    naive_val = float((1.0 + 1e16) - 1e16)

    return {
        "probe_shape_D_k": [8, 2],
        "gram_WtW_shape": [2, 2],
        "I_2_exact": [[1.0, 0.0], [0.0, 1.0]],
        "I_2_diag": 1.0,
        "I_2_off_diag": 0.0,
        "J_2_all_ones_defect_vs_I2": round(diff_J_vs_I, 6),
        "retracted_WtW_defect_fro": def_probe,
        "retracted_iters": it_probe,
        "projector_WWt_defect_vs_I8": round(diff_WWt_vs_ID, 6),
        "neumaier_1_plus_1e16_minus_1e16": neumaier_val,
        "naive_1_plus_1e16_minus_1e16": naive_val,
    }


def retrieve_axioms_dual_space(query: str, ollama_url: str, top_k: int = 3) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    texts = [query] + [f"{a['topic']}: {a['axiom']}" for a in CANONICAL_AXIOMS]
    m7 = embed_batch(ollama_url, PRIMARY_EMBED, texts)
    m3 = embed_batch(ollama_url, SECONDARY_EMBED, texts)
    vq7, vq3 = m7[0], m3[0]
    scored = []
    for idx, ax in enumerate(CANONICAL_AXIOMS):
        c7 = cosine_fp64(vq7, m7[idx + 1])
        c3 = cosine_fp64(vq3, m3[idx + 1])
        fused = 0.5 * (c7 + c3)
        scored.append((fused, c7, c3, ax))
    scored.sort(key=lambda x: x[0], reverse=True)
    selected = []
    for fused, c7, c3, ax in scored[:top_k]:
        selected.append({
            **ax,
            "cos_fused": round(fused, 6),
            "cos_768": round(c7, 6),
            "cos_384": round(c3, 6),
        })
    # Stiefel retraction on [vq, top_axioms...] in 768-D & 384-D
    top_indices = [CANONICAL_AXIOMS.index(next(a for a in CANONICAL_AXIOMS if a["id"] == s["id"])) + 1 for s in selected]
    W7, d7, i7 = stiefel_polar_order4(np.column_stack([vq7] + [m7[i] for i in top_indices]))
    W3, d3, i3 = stiefel_polar_order4(np.column_stack([vq3] + [m3[i] for i in top_indices]))
    return selected, {
        "axiom_subspace_768d": {"shape": list(W7.shape), "defect_fro": d7, "iters": i7},
        "axiom_subspace_384d": {"shape": list(W3.shape), "defect_fro": d3, "iters": i3},
    }


def verify_math_invariants(query: str, answer: str, done_reason: str) -> Dict[str, Any]:
    """Compuerta simbolica de consistencia algebraica para detectar deslices residuales del 1.5B."""
    violations: List[str] = []
    low = answer.lower()
    q_low = query.lower()

    if done_reason != "stop":
        violations.append("TRUNCATED_OUTPUT")

    # 1. Prohibido definir la matriz identidad como matriz de todos unos (sin negacion explicita)
    all_ones_pat = re.search(
        r"(?:todas\s+sus\s+entradas\s+(?:son\s+)?iguales\s+a\s+(?:uno|1)|matriz\s+de\s+todos\s+unos|all\s+entries\s+equal\s+to\s+(?:one|1))",
        low,
    )
    if all_ones_pat:
        span_start = max(0, all_ones_pat.start() - 40)
        ctx_before = low[span_start : all_ones_pat.start()]
        if not re.search(r"\bno\b|\bdistinta\b|\bdiferente\b|\bnot\b|\bnever\b", ctx_before):
            violations.append("IDENTITY_MATRIX_CONFUSED_WITH_ALL_ONES_J")

    # 2. Prohibido afirmar que ||W^T W - I||_F <= 1e-15 NO garantiza ortogonalidad/ortonormalidad de columnas
    if re.search(r"no\s+garantiza\s+que\s+(?:las\s+columnas\s+de\s+)?w\s+sea[n]?\s+orto(?:gonal|normal)", low):
        violations.append("FALSE_NEGATION_OF_COLUMN_ORTHONORMALITY")

    # 3. Si la pregunta pide explicitamente que garantiza Y que NO garantiza, exigir ambas caras + limite semantico
    asks_both = ("garantiza" in q_low and "no garantiza" in q_low) or ("guarantee" in q_low and "not guarantee" in q_low)
    if asks_both:
        has_positive = bool(re.search(r"ortonormal|ortogonal|norma\s+l2|diagonal", low))
        has_semantic_limit = bool(re.search(r"verdad|factual|sem[aá]ntic|alucinaci|fals[ao]", low))
        if not has_positive:
            violations.append("MISSING_GEOMETRIC_GUARANTEE")
        if not has_semantic_limit:
            violations.append("MISSING_SEMANTIC_TRUTH_NON_GUARANTEE")

    return {"passed": len(violations) == 0, "violations": violations}


def answer_with_1p5b_math_grounding(
    query: str,
    ollama_url: str,
    primary_model: str = CORE_MODEL,
    fallback_model: str = AUDITOR_MODEL,
) -> Dict[str, Any]:
    probe = execute_live_math_probe()
    axioms, ax_stiefel = retrieve_axioms_dual_space(query, ollama_url=ollama_url, top_k=3)
    axioms_block = "\n".join(f"- [{a['id']}] {a['topic']}: {a['axiom']}" for a in axioms)
    witness_block = (
        f"TESTIGO_NUMERICO_FP64_EN_SILICIO:\n"
        f"- Probe W shape={probe['probe_shape_D_k']}, W^T W shape={probe['gram_WtW_shape']}.\n"
        f"- Matriz identidad exacta I_2 = {probe['I_2_exact']} (1.0 en diagonal principal i=j, 0.0 fuera de diagonal i!=j; "
        f"distinta de la matriz de unos J_2 cuyo defecto ||J_2 - I_2||_F = {probe['J_2_all_ones_defect_vs_I2']}).\n"
        f"- Defecto Stiefel medido tras retraccion orden 4: ||W^T W - I_2||_F = {probe['retracted_WtW_defect_fro']:.3e} "
        f"en {probe['retracted_iters']} iteraciones; en cambio ||W W^T - I_8||_F = {probe['projector_WWt_defect_vs_I8']} (pues k < D).\n"
        f"- Prueba Neumaier [1.0, 1e16, -1e16]: Neumaier={probe['neumaier_1_plus_1e16_minus_1e16']} vs suma ingenua={probe['naive_1_plus_1e16_minus_1e16']}."
    )

    sys_msg = (
        "Sos el núcleo matemático soberano EINSOF-II (1.5B). Responde en castellano claro, riguroso y completo (3 a 5 oraciones) "
        "apoyándote ESTRICTAMENTE en AXIOMAS_RECUPERADOS y TESTIGO_NUMERICO_FP64_EN_SILICIO. "
        "Si la pregunta consulta qué garantiza y qué NO garantiza una cota, incluye explícitamente: "
        "(1) qué es I_k (1 en diagonal, 0 fuera de diagonal), (2) qué SÍ garantiza geométricamente (columnas ortonormales en FP64) y "
        "(3) qué NO garantiza (NO garantiza verdad factual/semántica del texto ni ausencia de alucinaciones, ni W W^T = I_D si k < D)."
    )
    usr_msg = f"AXIOMAS_RECUPERADOS:\n{axioms_block}\n\n{witness_block}\n\nPREGUNTA:\n{query}"

    gen1 = chat_ollama(ollama_url, primary_model, sys_msg, usr_msg, temperature=0.0, repeat_penalty=1.03, num_predict=300)
    gate1 = verify_math_invariants(query, gen1["text"], gen1["done_reason"])
    attempts = [{"attempt": 1, "model": primary_model, **gen1, "gate": gate1}]

    final_text = gen1["text"]
    final_model = primary_model
    final_done = gen1["done_reason"]
    final_gate = gate1

    if not gate1["passed"]:
        repair_usr = (
            f"{usr_msg}\n\n"
            f"CORRECCION_OBLIGATORIA: El borrador previo falló las compuertas {gate1['violations']}. "
            f"Corrige esos puntos explícitamente sin omitir ni la garantía geométrica (columnas ortonormales con I_k diagonal 1 y fuera 0) "
            f"ni el límite semántico (no garantiza verdad factual del texto)."
        )
        gen2 = chat_ollama(ollama_url, fallback_model, sys_msg, repair_usr, temperature=0.0, repeat_penalty=1.03, num_predict=320)
        gate2 = verify_math_invariants(query, gen2["text"], gen2["done_reason"])
        attempts.append({"attempt": 2, "model": fallback_model, **gen2, "gate": gate2})
        if gate2["passed"] or len(gate2["violations"]) <= len(gate1["violations"]):
            final_text = gen2["text"]
            final_model = fallback_model
            final_done = gen2["done_reason"]
            final_gate = gate2

    return {
        "answer": final_text,
        "selected_model": final_model,
        "done_reason": final_done,
        "invariant_gate": final_gate,
        "silicon_probe": probe,
        "retrieved_axioms": axioms,
        "axiom_stiefel": ax_stiefel,
        "attempts": attempts,
    }


# ==============================================================================
# SOLUCION LIMITE 2: Descomposicion Atomica + Stiefel P_e^perp + Jurado 1.5B CoT
# ==============================================================================

def _word_tokens(text: str) -> List[str]:
    return re.findall(r"[A-Za-zÁÉÍÓÚáéíóúÑñ0-9_.-]+", text)


def _anchor_tokens(text: str) -> List[str]:
    out = []
    for tok in _word_tokens(text):
        clean = tok.strip(".,;:()[]{}")
        if not clean:
            continue
        low = clean.lower()
        if low in _STOPWORDS or len(low) <= 1:
            continue
        out.append(low)
    return out


def split_atomic_clauses(text: str) -> List[str]:
    """Divide parrafos multicláusula en proposiciones atomicas sin romper siglas (cs.LG, .tex, 3.14)."""
    # 1. Separar por saltos de linea, ';', '·', '|' o punto seguido de espacio y mayuscula
    stage1 = re.split(r"[\n;|·]+|\.\s+(?=[A-ZÁÉÍÓÚ¿¡0-9])", text.strip())
    clauses: List[str] = []
    for seg in stage1:
        seg = seg.strip().rstrip(".")
        if not seg:
            continue
        # 2. Separar por comas
        comma_parts = [p.strip() for p in seg.split(",") if p.strip()]
        for cp in comma_parts:
            # 3. Separar por conjunciones coordinantes SOLO si ambos lados tienen >= 2 palabras
            conj_parts = re.split(r"\s+(?:y|e|pero|mientras\s+que|and|while|whereas|but)\s+", cp, flags=re.IGNORECASE)
            if len(conj_parts) > 1 and all(len(_word_tokens(p)) >= 2 for p in conj_parts):
                clauses.extend(p.strip() for p in conj_parts if p.strip())
            else:
                clauses.append(cp)
    return clauses if clauses else [text.strip()]


def _lexical_state_hint(clause: str) -> Optional[int]:
    has_pend = bool(_LEX_PENDING.search(clause))
    has_fail = bool(_LEX_FAILED.search(clause))
    has_comp = bool(_LEX_COMPLETED.search(clause))
    # Negacion explicita frente a completado ("no aprobo", "not endorsed", "sin aprobar")
    if has_comp and re.search(r"\b(?:no|not|never|sin|ni)\s+(?:\w+\s+){0,2}(?:aprob|endos|endorsed|approved|complet|exitos)", clause, re.IGNORECASE):
        return 1
    if has_pend and not has_fail:
        return 1
    if has_fail and not has_pend:
        return 2
    if has_comp and not has_pend and not has_fail:
        return 0
    return None


def _extract_first_json_obj(raw: str) -> Optional[Dict[str, Any]]:
    txt = raw.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.IGNORECASE | re.DOTALL).strip()
    m = re.search(r"\{.*\}", txt, re.DOTALL)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _classify_pair_cot_1p5b(ollama_url: str, model: str, src_clause: str, clm_clause: str) -> Dict[str, Any]:
    sys_cot = (
        "Sos un verificador lógico bilingüe estricto (EN/ES). Compara el ESTADO de HECHO_FUENTE con el ESTADO de AFIRMACION.\n"
        "1) Extrae literalmente estado_fuente (palabras de HECHO_FUENTE) y estado_afirmacion (palabras de AFIRMACION).\n"
        "2) Clasifica cada uno en: COMPLETADO (ej: approved, aprobado, ya endosado, endorsed, exitoso, activo, corriendo, pagada), "
        "PENDIENTE (ej: awaiting, esperando, pending, pendiente, en espera, en revisión) o "
        "FALLIDO (ej: failed, falló, blocked, bloqueado, rechazado, error).\n"
        "3) Si categoria_fuente == categoria_afirmacion (omitir un ID secundario NO es contradicción), veredicto = COINCIDE; si difieren, veredicto = CONTRADICE.\n"
        "Responde SOLO JSON válido en este orden exacto:\n"
        "{\"estado_fuente\": \"...\", \"categoria_fuente\": \"COMPLETADO|PENDIENTE|FALLIDO\", "
        "\"estado_afirmacion\": \"...\", \"categoria_afirmacion\": \"COMPLETADO|PENDIENTE|FALLIDO\", \"veredicto\": \"COINCIDE|CONTRADICE\"}"
    )
    out = chat_ollama(
        ollama_url,
        model,
        sys_cot,
        f"HECHO_FUENTE: {src_clause}\nAFIRMACION: {clm_clause}",
        temperature=0.0,
        repeat_penalty=1.02,
        num_predict=130,
    )
    parsed = _extract_first_json_obj(out["text"]) or {}
    est_a = str(parsed.get("estado_afirmacion") or "").strip()
    cf = str(parsed.get("categoria_fuente") or "").strip().upper()
    ca = str(parsed.get("categoria_afirmacion") or "").strip().upper()
    raw_v = str(parsed.get("veredicto") or "").strip().upper()

    # Guardia anti-fuga de span: estado_afirmacion no puede citar tokens exclusivos de HECHO_FUENTE
    span_leaked = False
    if est_a:
        est_tokens = [t.lower() for t in _word_tokens(est_a) if len(t) >= 3]
        clm_low = clm_clause.lower()
        src_low = src_clause.lower()
        if est_tokens and all((t not in clm_low and t in src_low) for t in est_tokens):
            span_leaked = True

    valid_cats = {"COMPLETADO", "PENDIENTE", "FALLIDO"}
    if not span_leaked and cf in valid_cats and ca in valid_cats:
        verdict = "COINCIDE" if cf == ca else "CONTRADICE"
    elif raw_v in {"COINCIDE", "CONTRADICE"}:
        verdict = raw_v
    else:
        verdict = "INDETERMINADO"

    return {
        "model": model,
        "verdict": verdict,
        "span_leaked": span_leaked,
        "parsed": parsed,
        "raw": out["text"],
        "latency_ms": out["latency_ms"],
    }


def audit_source_vs_draft_1p5b(
    source_text: str,
    draft_text: str,
    ollama_url: str,
    auditor_model: str = AUDITOR_MODEL,
    tiebreaker_model: str = CORE_MODEL,
) -> Dict[str, Any]:
    """Auditoria factual bilingüe closed-world con jurado soberano 1.5B + Stiefel P_e^perp."""
    t0 = time.perf_counter()
    src_clauses = split_atomic_clauses(source_text)
    drf_clauses = split_atomic_clauses(draft_text)

    # 1) Base ortonormal de estados U in St(3, 768) y St(3, 384)
    all_texts = STATE_ANCHORS + src_clauses + drf_clauses
    M7 = embed_batch(ollama_url, PRIMARY_EMBED, all_texts)
    M3 = embed_batch(ollama_url, SECONDARY_EMBED, all_texts)

    U7, def_u7, it_u7 = stiefel_polar_order4(M7[:3].T)
    U3, def_u3, it_u3 = stiefel_polar_order4(M3[:3].T)

    src_7 = M7[3 : 3 + len(src_clauses)]
    src_3 = M3[3 : 3 + len(src_clauses)]
    drf_7 = M7[3 + len(src_clauses) :]
    drf_3 = M3[3 + len(src_clauses) :]

    src_all_anchors = set(_anchor_tokens(source_text))
    src_numbers = set(re.findall(r"\b\d+(?:\.\d+)?\b", source_text))

    clause_reports: List[Dict[str, Any]] = []
    contradictions: List[str] = []
    ungrounded_claims: List[str] = []
    verified_ok: List[str] = []

    for j, clm in enumerate(drf_clauses):
        clm_anchors = set(_anchor_tokens(clm))
        clm_nums = set(re.findall(r"\b\d+(?:\.\d+)?\b", clm))
        # Detectar numeros o entidades propias (acronimos/nombres con mayuscula) inexistentes en toda la fuente
        proper_entities = {
            w for w in _word_tokens(clm)
            if len(w) >= 3 and (w.isupper() or (w[0].isupper() and w.lower() not in _STOPWORDS))
        }
        # Ignorar primera palabra de oracion si es palabra comun en castellano/ingles
        first_word = _word_tokens(clm)[0] if _word_tokens(clm) else ""
        unseen_proper = [
            e for e in proper_entities
            if e.lower() not in src_all_anchors and not (e == first_word and not e.isupper())
        ]
        unseen_nums = [n for n in clm_nums if n not in src_numbers]

        # Emparejar con la mejor clausula de FUENTE en doble espacio + Jaccard de anclas
        best_i = 0
        best_score = -2.0
        best_cos = 0.0
        best_overlap: List[str] = []
        for i, src_c in enumerate(src_clauses):
            sa = set(_anchor_tokens(src_c))
            inter = sorted(clm_anchors & sa)
            union = clm_anchors | sa
            jacc = (len(inter) / len(union)) if union else 0.0
            c_dual = 0.5 * cosine_fp64(drf_7[j], src_7[i]) + 0.5 * cosine_fp64(drf_3[j], src_3[i])
            score = c_dual + 0.40 * jacc
            if score > best_score:
                best_score = score
                best_cos = c_dual
                best_i = i
                best_overlap = inter

        matched_src = src_clauses[best_i]

        # Caso A: Entidad propia o numero inventado ausente en FUENTE
        if unseen_proper or unseen_nums or (not best_overlap and best_cos < 0.45):
            reason_parts = []
            if unseen_proper:
                reason_parts.append(f"entidad no presente en fuente: {', '.join(sorted(unseen_proper))}")
            if unseen_nums:
                reason_parts.append(f"número no presente en fuente: {', '.join(sorted(unseen_nums))}")
            if not reason_parts:
                reason_parts.append("sin respaldo léxico ni vectorial en fuente")
            reason_str = "; ".join(reason_parts)
            ungrounded_claims.append(f"'{clm}' -> NO_CONSTA_EN_FUENTE ({reason_str})")
            clause_reports.append({
                "claim": clm,
                "matched_source": matched_src,
                "dual_cosine": round(best_cos, 6),
                "shared_anchors": best_overlap,
                "final_verdict": "NO_CONSTA_EN_FUENTE",
                "reason": reason_str,
            })
            continue

        # Caso B: Proyeccion Residual de Gram-Schmidt P_e^perp v sobre St(3, D)
        entity_str = " ".join(best_overlap) if best_overlap else matched_src.split()[0]
        ve7 = unit_fp64(embed_batch(ollama_url, PRIMARY_EMBED, [entity_str])[0])
        ve3 = unit_fp64(embed_batch(ollama_url, SECONDARY_EMBED, [entity_str])[0])
        vs7, vc7 = unit_fp64(src_7[best_i]), unit_fp64(drf_7[j])
        vs3, vc3 = unit_fp64(src_3[best_i]), unit_fp64(drf_3[j])

        rs7 = unit_fp64(vs7 - float(np.dot(ve7, vs7)) * ve7)
        rc7 = unit_fp64(vc7 - float(np.dot(ve7, vc7)) * ve7)
        rs3 = unit_fp64(vs3 - float(np.dot(ve3, vs3)) * ve3)
        rc3 = unit_fp64(vc3 - float(np.dot(ve3, vc3)) * ve3)

        proj_s = 0.5 * (U7.T @ rs7) + 0.5 * (U3.T @ rs3)
        proj_c = 0.5 * (U7.T @ rc7) + 0.5 * (U3.T @ rc3)
        ax_s_vec, ax_c_vec = int(np.argmax(proj_s)), int(np.argmax(proj_c))

        # Combinar pista lexica determinista (si inequivoca) con eje continuo Stiefel
        lex_s, lex_c = _lexical_state_hint(matched_src), _lexical_state_hint(clm)
        ax_s = lex_s if lex_s is not None else ax_s_vec
        ax_c = lex_c if lex_c is not None else ax_c_vec
        vote_stiefel = "COINCIDE" if ax_s == ax_c else "CONTRADICE"

        # Voto 2: Gandalf 1.5B con CoT-first JSON y guardia anti-fuga
        g_vote = _classify_pair_cot_1p5b(ollama_url, auditor_model, matched_src, clm)
        votes = [vote_stiefel]
        if g_vote["verdict"] in {"COINCIDE", "CONTRADICE"} and not g_vote["span_leaked"]:
            votes.append(g_vote["verdict"])

        # Voto 3 (desempate solo cuando hay desacuerdo o fuga de span -> ahorro extremo de latencia)
        tb_vote = None
        if len(set(votes)) > 1 or len(votes) < 2:
            tb_vote = _classify_pair_cot_1p5b(ollama_url, tiebreaker_model, matched_src, clm)
            if tb_vote["verdict"] in {"COINCIDE", "CONTRADICE"}:
                votes.append(tb_vote["verdict"])

        n_contra = sum(1 for v in votes if v == "CONTRADICE")
        n_coinc = sum(1 for v in votes if v == "COINCIDE")
        final_v = "CONTRADICE" if n_contra > n_coinc else "COINCIDE"

        if final_v == "CONTRADICE":
            contradictions.append(
                f"En '{clm}': contradice la fuente '{matched_src}' "
                f"(fuente={STATE_LABELS[ax_s]} vs borrador={STATE_LABELS[ax_c]})."
            )
        else:
            verified_ok.append(f"'{clm}' coincide con '{matched_src}' ({STATE_LABELS[ax_s]}).")

        clause_reports.append({
            "claim": clm,
            "matched_source": matched_src,
            "dual_cosine": round(best_cos, 6),
            "shared_anchors": best_overlap,
            "stiefel_residual_axes": {"source_axis": STATE_LABELS[ax_s_vec], "claim_axis": STATE_LABELS[ax_c_vec]},
            "hybrid_state_axes": {"source_state": STATE_LABELS[ax_s], "claim_state": STATE_LABELS[ax_c]},
            "vote_stiefel_state": vote_stiefel,
            "vote_gandalf_1p5b": g_vote,
            "vote_tiebreaker_1p5b": tb_vote,
            "final_verdict": final_v,
        })

    # Sintesis closed-world determinista (cero entidades fuera de FUENTE U BORRADOR, cero eco)
    lines_out: List[str] = []
    if not contradictions and not ungrounded_claims:
        lines_out.append("- Errores/contradicciones detectadas: Ninguno (todas las cláusulas coinciden con la fuente).")
    else:
        for c_err in contradictions:
            lines_out.append(f"- CONTRADICCIÓN DETECTADA: {c_err}")
        for u_err in ungrounded_claims:
            lines_out.append(f"- AFIRMACIÓN SIN RESPALDO EN FUENTE: {u_err}")
    lines_out.append(f"- Cláusulas verificadas conformes ({len(verified_ok)}/{len(drf_clauses)}): " + ("; ".join(verified_ok) if verified_ok else "Ninguna."))

    # Retraccion Stiefel conjunta de toda la auditoria para el slab PMTP
    W7_all, def7_all, it7_all = stiefel_polar_order4(np.vstack([src_7, drf_7]).T) if (len(src_clauses) + len(drf_clauses)) <= 384 else (U7, def_u7, it_u7)
    W3_all, def3_all, it3_all = stiefel_polar_order4(np.vstack([src_3, drf_3]).T) if (len(src_clauses) + len(drf_clauses)) <= 384 else (U3, def_u3, it_u3)

    return {
        "passed_all_claims": (len(contradictions) == 0 and len(ungrounded_claims) == 0),
        "contradictions_count": len(contradictions),
        "ungrounded_count": len(ungrounded_claims),
        "verified_ok_count": len(verified_ok),
        "closed_world_summary": "\n".join(lines_out),
        "clauses": clause_reports,
        "state_basis_stiefel": {
            "U768_defect_fro": def_u7,
            "U768_iters": it_u7,
            "U384_defect_fro": def_u3,
            "U384_iters": it_u3,
        },
        "audit_manifold_stiefel": {
            "W768_shape": list(W7_all.shape),
            "W768_defect_fro": def7_all,
            "W384_shape": list(W3_all.shape),
            "W384_defect_fro": def3_all,
        },
        "W768": W7_all,
        "W384": W3_all,
        "total_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    }
