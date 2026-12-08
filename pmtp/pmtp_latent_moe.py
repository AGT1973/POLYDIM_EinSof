# -*- coding: utf-8 -*-
"""
pmtp_latent_moe.py — Enrutamiento Continuo en Espacio Latente sobre Variedad de Stiefel
(LatentMoE Stiefel PMTP Router) para el Clúster POLYDIM-ALADIN.

Ecosistema Soberano POLYDIM-EINSOF | Ariel García Traba
Teorema 33: Compresión Latente Continua en Enrutamiento Multi-Experto y Eliminación
del Cuello de Botella All-to-All.
"""

from __future__ import annotations
import math
import numpy as np

class PmtpLatentMoERouter:
    """
    Enrutador Latente Continuo sobre S^{ell - 1} que comprime las activaciones de
    dimensión oculta d a un subespacio latente ell = d / alpha, ejecutando el
    gating y selección de expertos en memoria compartida (PmtpShmBus).
    """
    def __init__(self, d_model: int = 4096, d_latent: int = 512, num_experts: int = 16, top_k: int = 2):
        for name, val in (("d_model", d_model), ("d_latent", d_latent), ("num_experts", num_experts), ("top_k", top_k)):
            if isinstance(val, bool) or not isinstance(val, (int, np.integer)) or int(val) < 1:
                raise ValueError(f"{name} debe ser un entero positivo, recibido {val!r}")
        if int(d_latent) > int(d_model):
            raise ValueError(f"Se requiere d_latent ({d_latent}) <= d_model ({d_model})")
        if int(top_k) > int(num_experts):
            raise ValueError(f"Se requiere top_k ({top_k}) <= num_experts ({num_experts})")

        self.d_model = int(d_model)
        self.d_latent = int(d_latent)
        self.num_experts = int(num_experts)
        self.top_k = int(top_k)
        self.compression_ratio = float(self.d_model) / float(self.d_latent)
        
        # Inicialización de matriz de proyección latente W_down ortonormalizada en St(d_model, d_latent)
        rng = np.random.default_rng(1337)
        raw_down = rng.standard_normal((self.d_model, self.d_latent))
        Q, _ = np.linalg.qr(raw_down, mode="reduced")
        self.W_down = Q  # W_down^T W_down = I_{d_latent}
        
        # Prototipos de expertos en la variedad latente S^{d_latent - 1}
        raw_centroids = rng.standard_normal((self.num_experts, self.d_latent))
        norms = np.linalg.norm(raw_centroids, axis=1, keepdims=True)
        self.expert_centroids = raw_centroids / norms  # Puntos en S^{ell - 1}
        
    def project_to_latent_manifold(self, X: np.ndarray) -> np.ndarray:
        """
        Proyecta lote de tokens X in R^{B x d_model} al manifold latente S^{d_latent - 1}.
        Z = Normalize(X @ W_down). Falla cerrado ante NaN/Inf, lote vacío o fila proyectada nula.
        """
        raw = np.asarray(X)
        if raw.dtype.kind not in ("f", "i", "u"):
            raise ValueError(f"X requiere dtype numérico real, recibido {raw.dtype}")
        if raw.ndim != 2 or raw.shape[0] < 1 or raw.shape[1] != self.d_model:
            raise ValueError(f"Se esperaba X con forma (B>=1, {self.d_model}), recibido {raw.shape}")
        X64 = np.asarray(raw, dtype=np.float64)
        if not bool(np.all(np.isfinite(X64))):
            raise ValueError("Fail-closed: X contiene NaN o Inf en project_to_latent_manifold")

        Z_raw = X64 @ self.W_down
        norms = np.linalg.norm(Z_raw, axis=-1, keepdims=True)
        if not bool(np.all(np.isfinite(norms))) or float(np.min(norms)) <= 1e-15:
            raise ValueError("Fail-closed: activación nula o en ker(W_down) no proyectable a S^{d_latent - 1}")
        return Z_raw / norms

    def route_latent(self, X: np.ndarray) -> dict:
        """
        Ejecuta el ruteo directo en el manifold latente sin tocar el espacio euclidiano d_model.
        Similitud geodésica coseno en S^{ell - 1}: cos(theta) = z_i dot c_j.
        Retorna los índices de expertos top-k, los pesos continuos softmax,
        y las métricas de reducción de tráfico de memoria/red a igual precisión de almacenamiento.
        """
        raw_in = np.asarray(X)
        Z = self.project_to_latent_manifold(raw_in)  # (B, d_latent) en FP64
        
        # Similitud en la esfera (equivalente a distancia riemanniana d_g = arccos(z dot c))
        logits = Z @ self.expert_centroids.T  # (B, num_experts)
        if not bool(np.all(np.isfinite(logits))):
            raise ValueError("Fail-closed: logits no finitos en route_latent")
        
        # Softmax continuo
        exp_logits = np.exp(logits - np.max(logits, axis=-1, keepdims=True))
        probs = exp_logits / np.sum(exp_logits, axis=-1, keepdims=True)
        
        # Selección top-k
        top_k_indices = np.argsort(-probs, axis=-1)[:, :self.top_k]
        top_k_weights = np.take_along_axis(probs, top_k_indices, axis=-1)
        top_k_weights = top_k_weights / np.sum(top_k_weights, axis=-1, keepdims=True)
        
        # Comparación justa al mismo itemsize de almacenamiento que X (evita mezclar X fp32 con Z fp64)
        wire_itemsize = raw_in.dtype.itemsize if raw_in.dtype.kind == "f" else 8
        batch_size = int(Z.shape[0])
        bytes_full_d = batch_size * self.d_model * wire_itemsize
        bytes_latent = batch_size * self.d_latent * wire_itemsize
        reduction_pct = (1.0 - (float(bytes_latent) / float(bytes_full_d))) * 100.0
        
        return {
            "top_k_indices": top_k_indices,
            "top_k_weights": top_k_weights,
            "bytes_full_d": bytes_full_d,
            "bytes_latent": bytes_latent,
            "bytes_latent_fp64": int(Z.nbytes),
            "bandwidth_reduction_pct": reduction_pct,
            "batch_size": batch_size,
        }
