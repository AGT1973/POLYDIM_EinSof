# ============================================================================
# PMTP CELLULAR SHEAF ROUTING, HODGE 1-LAPLACIAN & SUBMERSION COHOMOLOGY
# Proyecto: PMTP (Polydim Memory Tensor Protocol) — Deep Council Fase 3 (Area 5)
# Autor: Ariel García Traba — Independent Research / EinsofOS
# Base Teórica: Riemannian Submersion Cohomology & Hodge 1-Laplacian on
#               Cellular Sheaves (Zenodo 24802013), St(k,D) -> Gr(k,D)
# ============================================================================
"""
Enrutamiento inter-agente sobre haces celulares (Cellular Sheaves) con mapas
de restricción isométricos en St(d_e, d_v), descomposición ortogonal de Hodge
en 1-cocadenas (L_1 = delta_0 delta_0^T + delta_1^T delta_1) y verificación de
escisión horizontal/vertical de submersión riemanniana pi: St(k,D) -> Gr(k,D).
"""

from dataclasses import dataclass
import math
from typing import Dict, List, Optional, Sequence, Tuple
import numpy as np


@dataclass(frozen=True)
class HodgeDecompositionResult:
    gradient_flow: np.ndarray
    curl_flow: np.ndarray
    harmonic_flow: np.ndarray
    orthogonality_error: float
    harmonic_l1_residual: float
    harmonic_energy_ratio: float
    betti_1_est: int


@dataclass(frozen=True)
class SheafDiffusionResult:
    x_final: np.ndarray
    initial_frustration: float
    final_frustration: float
    step_size: float
    iterations: int
    topological_obstruction: bool


@dataclass(frozen=True)
class SubmersionSplitResult:
    horizontal: np.ndarray
    vertical: np.ndarray
    orthogonality_error: float
    reconstruction_error: float
    vertical_norm: float
    horizontal_norm: float


@dataclass(frozen=True)
class OrthogonalConnectionResult:
    edge: Tuple[int, int]
    connection_matrix: np.ndarray
    orthogonality_defect: float
    alignment_residual: float


@dataclass(frozen=True)
class LoopHolonomyResult:
    cycle_nodes: Tuple[int, ...]
    holonomy_matrix: np.ndarray
    holonomy_residual: float
    orthogonality_defect: float
    flat_bundle: bool


class CellularSheafRouter:
    """
    Haz celular sobre grafo dirigido con 2-símplices (triángulos) opcionales.
    - Nodos v in [0, num_nodes), stalk dim d_node.
    - Aristas e = (u, v) con mapas de restricción isométricos F_u, F_v in St(d_edge, d_node)^T
      (i.e. matrices d_edge x d_node con filas ortonormales: F F^T = I_{d_edge}).
    - Triángulos orientados t = (e_uv_idx, e_vw_idx, e_uw_idx) para delta_1 y L_1.
    """

    def __init__(
        self,
        num_nodes: int,
        node_dim: int,
        edge_dim: Optional[int] = None,
        isometry_tol: float = 1e-12,
    ) -> None:
        if num_nodes < 2 or node_dim < 1:
            raise ValueError("num_nodes >= 2 y node_dim >= 1 son obligatorios")
        self.num_nodes = int(num_nodes)
        self.node_dim = int(node_dim)
        self.edge_dim = int(edge_dim if edge_dim is not None else node_dim)
        if self.edge_dim > self.node_dim or self.edge_dim < 1:
            raise ValueError("edge_dim debe cumplir 1 <= edge_dim <= node_dim")
        self.isometry_tol = float(isometry_tol)

        self._edges: List[Tuple[int, int, np.ndarray, np.ndarray, float]] = []
        self._triangles: List[Tuple[int, int, int, np.ndarray, np.ndarray, np.ndarray]] = []

    def _validate_restriction(self, F: Optional[np.ndarray]) -> np.ndarray:
        if F is None:
            return np.eye(self.edge_dim, self.node_dim, dtype=np.float64)
        arr = np.asarray(F, dtype=np.float64)
        if arr.shape != (self.edge_dim, self.node_dim) or not bool(np.all(np.isfinite(arr))):
            raise ValueError(
                f"Mapa de restricción inválido: shape {arr.shape} != {(self.edge_dim, self.node_dim)} o no finito"
            )
        gram = arr @ arr.T
        defect = float(np.max(np.abs(gram - np.eye(self.edge_dim, dtype=np.float64))))
        if defect > self.isometry_tol:
            raise ValueError(f"Mapa de restricción viola co-isometría Stiefel: defect={defect:.3e}")
        return arr.copy()

    def add_edge(
        self,
        u: int,
        v: int,
        F_u: Optional[np.ndarray] = None,
        F_v: Optional[np.ndarray] = None,
        weight: float = 1.0,
    ) -> int:
        if not (0 <= u < self.num_nodes and 0 <= v < self.num_nodes) or u == v:
            raise ValueError(f"Arista inválida ({u}, {v})")
        w = float(weight)
        if not math.isfinite(w) or w <= 0.0:
            raise ValueError(f"Peso de arista debe ser finito > 0, recibido {weight}")
        Fu = self._validate_restriction(F_u)
        Fv = self._validate_restriction(F_v)
        idx = len(self._edges)
        self._edges.append((int(u), int(v), Fu, Fv, w))
        return idx

    def add_triangle(
        self,
        e_uv_idx: int,
        e_vw_idx: int,
        e_uw_idx: int,
        T_uv: Optional[np.ndarray] = None,
        T_vw: Optional[np.ndarray] = None,
        T_uw: Optional[np.ndarray] = None,
    ) -> int:
        """Registra un 2-símplice sobre aristas existentes (e_uv, e_vw, e_uw)."""
        n_e = len(self._edges)
        for idx in (e_uv_idx, e_vw_idx, e_uw_idx):
            if not (0 <= idx < n_e):
                raise IndexError(f"Índice de arista fuera de rango: {idx}")

        def _val_tri(T: Optional[np.ndarray]) -> np.ndarray:
            if T is None:
                return np.eye(self.edge_dim, dtype=np.float64)
            arr = np.asarray(T, dtype=np.float64)
            if arr.shape != (self.edge_dim, self.edge_dim) or not bool(np.all(np.isfinite(arr))):
                raise ValueError("Operador de 2-símplice inválido")
            defect = float(np.max(np.abs(arr.T @ arr - np.eye(self.edge_dim, dtype=np.float64))))
            if defect > self.isometry_tol:
                raise ValueError(f"Operador de triángulo no ortogonal: defect={defect:.3e}")
            return arr.copy()

        t_idx = len(self._triangles)
        self._triangles.append(
            (int(e_uv_idx), int(e_vw_idx), int(e_uw_idx), _val_tri(T_uv), _val_tri(T_vw), _val_tri(T_uw))
        )
        return t_idx

    def build_coboundary_0(self) -> Tuple[np.ndarray, np.ndarray]:
        """Construye operador 0-cofrontera delta_0 (|E|*d_e x |V|*d_v) y pesos de arista W_1."""
        if not self._edges:
            raise ValueError("El grafo de haz celular no tiene aristas")
        n_rows = len(self._edges) * self.edge_dim
        n_cols = self.num_nodes * self.node_dim
        d0 = np.zeros((n_rows, n_cols), dtype=np.float64)
        w_diag = np.zeros(n_rows, dtype=np.float64)

        for e_idx, (u, v, Fu, Fv, w) in enumerate(self._edges):
            r0 = e_idx * self.edge_dim
            r1 = r0 + self.edge_dim
            d0[r0:r1, v * self.node_dim : (v + 1) * self.node_dim] += Fv
            d0[r0:r1, u * self.node_dim : (u + 1) * self.node_dim] -= Fu
            w_diag[r0:r1] = w
        return d0, np.diag(w_diag)

    def build_coboundary_1(self) -> np.ndarray:
        """Construye operador 1-cofrontera delta_1 (|T|*d_e x |E|*d_e)."""
        n_cols = len(self._edges) * self.edge_dim
        if not self._triangles:
            return np.zeros((0, n_cols), dtype=np.float64)
        n_rows = len(self._triangles) * self.edge_dim
        d1 = np.zeros((n_rows, n_cols), dtype=np.float64)
        for t_idx, (e_uv, e_vw, e_uw, T_uv, T_vw, T_uw) in enumerate(self._triangles):
            r0 = t_idx * self.edge_dim
            r1 = r0 + self.edge_dim
            d1[r0:r1, e_uv * self.edge_dim : (e_uv + 1) * self.edge_dim] += T_uv
            d1[r0:r1, e_vw * self.edge_dim : (e_vw + 1) * self.edge_dim] += T_vw
            d1[r0:r1, e_uw * self.edge_dim : (e_uw + 1) * self.edge_dim] -= T_uw
        return d1

    def laplacian_0(self) -> np.ndarray:
        d0, w1 = self.build_coboundary_0()
        return d0.T @ w1 @ d0

    def hodge_laplacian_1(self, whitened: bool = True) -> np.ndarray:
        """
        Hodge 1-Laplacian ponderado por W_1 (con W_0 = I, W_2 = I):
        - whitened=True (por defecto): forma simétrica blanqueada en coordenadas W_1^{1/2} omega:
            L_1^{sym} = W_1^{1/2} delta_0 delta_0^T W_1^{1/2} + W_1^{-1/2} delta_1^T delta_1 W_1^{-1/2}
        - whitened=False: operador W_1-autoadjunto en coordenadas crudas de 1-cocadena:
            Delta_1 = delta_0 delta_0^T W_1 + W_1^{-1} delta_1^T delta_1
        Ambas coinciden idénticamente con delta_0 delta_0^T + delta_1^T delta_1 cuando W_1 = I.
        """
        d0, w1 = self.build_coboundary_0()
        d1 = self.build_coboundary_1()
        w_diag = np.diag(w1)
        if not bool(np.all(np.isfinite(w_diag))) or bool(np.any(w_diag <= 0.0)):
            raise ValueError("Pesos de arista W_1 deben ser finitos y estrictamente positivos")
        if whitened:
            w_sqrt = np.sqrt(w_diag)
            w_inv_sqrt = 1.0 / w_sqrt
            d0_w = w_sqrt[:, None] * d0
            l1_down = d0_w @ d0_w.T
            if d1.shape[0] > 0:
                d1_t_w = w_inv_sqrt[:, None] * d1.T
                l1_up = d1_t_w @ d1_t_w.T
            else:
                l1_up = np.zeros_like(l1_down)
            L1 = l1_down + l1_up
            return 0.5 * (L1 + L1.T)
        else:
            w_inv = 1.0 / w_diag
            l1_down = (d0 @ d0.T) * w_diag[None, :]
            l1_up = (w_inv[:, None] * (d1.T @ d1)) if d1.shape[0] > 0 else np.zeros_like(l1_down)
            return l1_down + l1_up

    def cochain_complex_defect(self) -> float:
        """Mide ||delta_1 @ delta_0||_F (debe ser ~0 en haces cohomológicamente compatibles)."""
        d0, _ = self.build_coboundary_0()
        d1 = self.build_coboundary_1()
        if d1.shape[0] == 0:
            return 0.0
        return float(np.linalg.norm(d1 @ d0, ord="fro"))

    def diffuse_0_cochain(
        self,
        x0: np.ndarray,
        steps: int = 80,
        step_size: Optional[float] = None,
        obstruction_tol: float = 1e-6,
        anchor_alpha: float = 0.0,
    ) -> SheafDiffusionResult:
        """
        Difusión armónica sobre L_0 para consenso inter-agente.
        Detecta obstrucción cohomológica (topological_obstruction=True) cuando
        la energía de Dirichlet normalizada por la energía final (o el colapso
        total de señal por ker(L_0)={0}) revela torsión de holonomía.
        """
        x = np.asarray(x0, dtype=np.float64).reshape(-1)
        expected = self.num_nodes * self.node_dim
        if x.size != expected or not bool(np.all(np.isfinite(x))):
            raise ValueError(f"0-cocadena inválida: esperado tamaño {expected} finito")
        if steps < 1:
            raise ValueError("steps debe ser >= 1")
        if anchor_alpha < 0.0 or not math.isfinite(anchor_alpha):
            raise ValueError("anchor_alpha debe ser finito >= 0")

        L0 = self.laplacian_0()
        L0_sym = 0.5 * (L0 + L0.T)
        evals0, evecs0 = np.linalg.eigh(L0_sym)
        lam_max_raw = float(np.max(evals0)) if evals0.size > 0 else 0.0
        lam_max = lam_max_raw + float(anchor_alpha)
        eta = float(step_size) if step_size is not None else (0.9 / max(lam_max, 1.0))
        if lam_max > 0.0 and eta >= 2.0 / lam_max:
            raise ValueError(f"Paso inestable eta={eta:.4g} >= 2/lambda_max={2.0/lam_max:.4g}")

        init_frust = float(x.T @ L0_sym @ x)
        cur = x.copy()
        for _ in range(steps):
            grad = L0_sym @ cur
            if anchor_alpha > 0.0:
                grad = grad + anchor_alpha * (cur - x)
            cur = cur - eta * grad
        final_frust = float(max(0.0, float(cur.T @ L0_sym @ cur)))
        init_norm_sq = max(float(np.dot(x, x)), 1e-12)

        # Prueba espectral exacta de obstrucción cohomológica sobre ker(L_0) (independiente de mezcla lenta)
        ker_tol = max(1e-10, 1e-11 * max(1.0, lam_max_raw))
        ker_mask = np.abs(evals0) <= ker_tol
        if not bool(np.any(ker_mask)):
            obstructed = True
        else:
            U0 = evecs0[:, ker_mask]
            x_ker = U0 @ (U0.T @ x)
            ker_energy_ratio = float(np.dot(x_ker, x_ker)) / init_norm_sq
            obstructed = ker_energy_ratio < obstruction_tol
        return SheafDiffusionResult(
            x_final=cur.reshape(self.num_nodes, self.node_dim),
            initial_frustration=init_frust,
            final_frustration=final_frust,
            step_size=eta,
            iterations=steps,
            topological_obstruction=obstructed,
        )

    def hodge_decompose_1_cochain(
        self,
        edge_flow: np.ndarray,
        kernel_tol: float = 1e-9,
    ) -> HodgeDecompositionResult:
        """
        Descomposición ortogonal de Hodge sobre 1-cocadenas (flujos en aristas):
          omega = omega_grad (im delta_0) + omega_curl (im delta_1^T) + omega_harm (ker L_1).
        Nota: válido en haces cohomológicamente compatibles (delta_1 @ delta_0 == 0);
        si delta_1 @ delta_0 != 0, aplica proyección en el subespacio ortogonal conjunto.
        """
        omega = np.asarray(edge_flow, dtype=np.float64).reshape(-1)
        expected = len(self._edges) * self.edge_dim
        if omega.size != expected or not bool(np.all(np.isfinite(omega))):
            raise ValueError(f"1-cocadena inválida: tamaño esperado {expected} finito")

        d0, w1 = self.build_coboundary_0()
        d1 = self.build_coboundary_1()
        w_diag = np.diag(w1)
        w_sqrt = np.sqrt(w_diag)
        w_inv_sqrt = 1.0 / w_sqrt

        # Coordenadas blanqueadas bajo métrica W_1: <u, v>_{W_1} = (W_1^{1/2} u)^T (W_1^{1/2} v)
        omega_w = w_sqrt * omega
        d0_w = w_sqrt[:, None] * d0
        L1_sym = self.hodge_laplacian_1(whitened=True)

        if d1.shape[0] > 0:
            d1_t_w = w_inv_sqrt[:, None] * d1.T
            # Mínimos cuadrados conjuntos sobre [d0_w, d1_t_w] para garantizar que el residuo
            # armónico pertenezca a ker(L1_sym) = (im(d0_w) + im(d1_t_w))^perp incluso si d1 @ d0 != 0
            n_c0 = d0_w.shape[1]
            joint_A = np.hstack([d0_w, d1_t_w])
            sol, _, _, _ = np.linalg.lstsq(joint_A, omega_w, rcond=None)
            phi = sol[:n_c0]
            psi = sol[n_c0:]
            w_grad_w = d0_w @ phi
            w_curl_w = d1_t_w @ psi
        else:
            phi, _, _, _ = np.linalg.lstsq(d0_w, omega_w, rcond=None)
            w_grad_w = d0_w @ phi
            w_curl_w = np.zeros_like(omega_w)

        w_harm_w = omega_w - w_grad_w - w_curl_w

        # Mapear componentes de vuelta a coordenadas crudas de 1-cocadena preservando suma exacta
        w_grad = w_inv_sqrt * w_grad_w
        w_curl = w_inv_sqrt * w_curl_w
        w_harm = omega - w_grad - w_curl

        # Verificar ortogonalidad mutua en métrica W_1 y residuo armónico L_1
        norm_total_w = max(float(np.linalg.norm(omega_w)), 1e-12)
        ortho_err = max(
            abs(float(np.dot(w_grad_w, w_curl_w))),
            abs(float(np.dot(w_grad_w, w_harm_w))),
            abs(float(np.dot(w_curl_w, w_harm_w))),
        ) / (norm_total_w * norm_total_w)
        harm_l1_res = float(np.linalg.norm(L1_sym @ w_harm_w)) / norm_total_w
        harm_ratio = float(np.dot(w_harm_w, w_harm_w)) / (norm_total_w * norm_total_w)

        evals = np.linalg.eigvalsh(L1_sym)
        betti_1 = int(np.sum(np.abs(evals) <= kernel_tol))

        return HodgeDecompositionResult(
            gradient_flow=w_grad,
            curl_flow=w_curl,
            harmonic_flow=w_harm,
            orthogonality_error=float(ortho_err),
            harmonic_l1_residual=harm_l1_res,
            harmonic_energy_ratio=harm_ratio,
            betti_1_est=betti_1,
        )

    @staticmethod
    def verify_submersion_cohomology(U: np.ndarray, tangent_delta: np.ndarray) -> SubmersionSplitResult:
        """
        Escisión horizontal/vertical de la submersión riemanniana pi: St(k,D) -> Gr(k,D):
          Delta = Delta_V + Delta_H, con Delta_V = U * sym_skew(U^T Delta) in V_U
          y Delta_H = (I - U U^T) Delta in H_U (U^T Delta_H = 0).
        """
        U_arr = np.asarray(U, dtype=np.float64)
        D_arr = np.asarray(tangent_delta, dtype=np.float64)
        if U_arr.ndim != 2 or D_arr.shape != U_arr.shape:
            raise ValueError(f"Dimensiones incompatibles: U={U_arr.shape}, Delta={D_arr.shape}")
        if not (bool(np.all(np.isfinite(U_arr))) and bool(np.all(np.isfinite(D_arr)))):
            raise ValueError("Entradas no finitas en verify_submersion_cohomology")
        k = U_arr.shape[1]
        gram = U_arr.T @ U_arr
        if float(np.max(np.abs(gram - np.eye(k, dtype=np.float64)))) > 1e-12:
            raise ValueError("U no pertenece a St(k, D)")

        # Proyección en T_U St(k,D): remover parte simétrica de U^T Delta
        ut_d = U_arr.T @ D_arr
        skew = 0.5 * (ut_d - ut_d.T)
        vert = U_arr @ skew
        # Parte horizontal (I - U U^T) Delta
        horiz = D_arr - U_arr @ ut_d
        tan_proj = vert + horiz
        # Error de reconstrucción respecto al vector proyectado al espacio tangente T_U St(k,D)
        recon_err = float(np.linalg.norm((D_arr - U_arr @ (0.5 * (ut_d + ut_d.T))) - tan_proj))
        ortho_err = float(abs(np.sum(horiz * vert)))
        return SubmersionSplitResult(
            horizontal=horiz,
            vertical=vert,
            orthogonality_error=ortho_err,
            reconstruction_error=recon_err,
            vertical_norm=float(np.linalg.norm(vert)),
            horizontal_norm=float(np.linalg.norm(horiz)),
        )

    def _edge_lookup(self) -> Dict[Tuple[int, int], Tuple[np.ndarray, np.ndarray, bool]]:
        lookup: Dict[Tuple[int, int], Tuple[np.ndarray, np.ndarray, bool]] = {}
        for u, v, Fu, Fv, _w in self._edges:
            lookup[(u, v)] = (Fu, Fv, False)
            lookup[(v, u)] = (Fv, Fu, True)
        return lookup

    def compute_orthogonal_connection(
        self,
        u: int,
        v: int,
        U_uv: Optional[np.ndarray] = None,
    ) -> OrthogonalConnectionResult:
        """
        Procrustes/Polar orthogonal connection U_{uv} in O(edge_dim) aligning F_u to F_v
        along edge (u, v) (Dissent Mitigation #2 / Vector Bundle Attention arXiv:2612.21874).
        """
        lookup = self._edge_lookup()
        if (u, v) not in lookup:
            raise KeyError(f"Arista ({u}, {v}) no registrada en CellularSheafRouter")
        Fu, Fv, _ = lookup[(u, v)]
        if U_uv is None:
            M = Fv @ Fu.T
            P, _, Qt = np.linalg.svd(M, full_matrices=False)
            U = (P @ Qt).astype(np.float64)
        else:
            U = np.asarray(U_uv, dtype=np.float64)
            if U.shape != (self.edge_dim, self.edge_dim) or not bool(np.all(np.isfinite(U))):
                raise ValueError(f"Conexión U_uv inválida: shape {U.shape}")
        ortho_defect = float(np.linalg.norm(U.T @ U - np.eye(self.edge_dim, dtype=np.float64), ord="fro"))
        if ortho_defect > self.isometry_tol:
            raise ValueError(f"Conexión U_uv no pertenece a O({self.edge_dim}): defect={ortho_defect:.3e}")
        align_res = float(np.linalg.norm(U @ Fu - Fv, ord="fro"))
        return OrthogonalConnectionResult(
            edge=(int(u), int(v)),
            connection_matrix=U,
            orthogonality_defect=ortho_defect,
            alignment_residual=align_res,
        )

    def compute_cycle_holonomy_residual(
        self,
        node_cycle: Sequence[int],
        connections: Optional[Dict[Tuple[int, int], np.ndarray]] = None,
        holonomy_tol: float = 1e-10,
    ) -> LoopHolonomyResult:
        """
        Computa el transporte paralelo acumulado alrededor de un ciclo cerrado de nodos
        [v_0, v_1, ..., v_{m-1}] y mide el residuo de holonomía ||H - I_k||_F.
        """
        nodes = [int(x) for x in node_cycle]
        if len(nodes) < 2:
            raise ValueError("El ciclo requiere al menos 2 nodos")
        H = np.eye(self.edge_dim, dtype=np.float64)
        conn_map = connections or {}
        for idx in range(len(nodes)):
            u = nodes[idx]
            v = nodes[(idx + 1) % len(nodes)]
            if (u, v) in conn_map:
                U_step = self.compute_orthogonal_connection(u, v, U_uv=conn_map[(u, v)]).connection_matrix
            elif (v, u) in conn_map:
                U_step = self.compute_orthogonal_connection(v, u, U_uv=conn_map[(v, u)]).connection_matrix.T
            else:
                U_step = self.compute_orthogonal_connection(u, v).connection_matrix
            H = U_step @ H

        eye = np.eye(self.edge_dim, dtype=np.float64)
        hol_res = float(np.linalg.norm(H - eye, ord="fro"))
        ortho_def = float(np.linalg.norm(H.T @ H - eye, ord="fro"))
        return LoopHolonomyResult(
            cycle_nodes=tuple(nodes),
            holonomy_matrix=H,
            holonomy_residual=hol_res,
            orthogonality_defect=ortho_def,
            flat_bundle=(hol_res <= float(holonomy_tol)),
        )

    def bundle_attention_transport(
        self,
        node_features: np.ndarray,
        beta: float = 1.0,
        connections: Optional[Dict[Tuple[int, int], np.ndarray]] = None,
    ) -> Tuple[np.ndarray, float]:
        """
        Vector Bundle Attention: transporta fibras vecinas via U_{uv} in O(d_e) antes
        de la agregación por atención geodésica en el haz celular.
        Retorna (updated_edge_fibers (num_nodes, edge_dim), max_connection_orthogonality_defect).
        """
        X = np.asarray(node_features, dtype=np.float64)
        if X.shape != (self.num_nodes, self.node_dim) or not bool(np.all(np.isfinite(X))):
            raise ValueError(f"node_features debe ser ({self.num_nodes}, {self.node_dim}) finito")
        if not self._edges:
            raise ValueError("El haz celular no tiene aristas")

        conn_map = connections or {}
        incoming: List[List[Tuple[np.ndarray, float]]] = [[] for _ in range(self.num_nodes)]
        max_defect = 0.0
        scale = float(beta) / math.sqrt(float(self.edge_dim))

        # Proyección local base usando la primera restricción incidente o identidad truncada
        base_proj = [np.eye(self.edge_dim, self.node_dim, dtype=np.float64) for _ in range(self.num_nodes)]
        for u, v, Fu, Fv, _w in self._edges:
            base_proj[u] = Fu
            base_proj[v] = Fv

        for u, v, Fu, Fv, w in self._edges:
            res_uv = self.compute_orthogonal_connection(u, v, U_uv=conn_map.get((u, v)))
            max_defect = max(max_defect, res_uv.orthogonality_defect)
            xu = Fu @ X[u]
            xv = Fv @ X[v]
            xu_to_v = res_uv.connection_matrix @ xu
            xv_to_u = res_uv.connection_matrix.T @ xv
            score_uv = scale * float(np.dot(xv, xu_to_v)) + math.log(max(w, 1e-12))
            score_vu = scale * float(np.dot(xu, xv_to_u)) + math.log(max(w, 1e-12))
            incoming[v].append((xu_to_v, score_uv))
            incoming[u].append((xv_to_u, score_vu))

        out = np.zeros((self.num_nodes, self.edge_dim), dtype=np.float64)
        for node in range(self.num_nodes):
            x_self = base_proj[node] @ X[node]
            msgs = incoming[node] + [(x_self, scale * float(np.dot(x_self, x_self)))]
            scores = np.array([m[1] for m in msgs], dtype=np.float64)
            scores -= float(np.max(scores))
            weights = np.exp(scores)
            weights /= float(np.sum(weights))
            acc = np.zeros(self.edge_dim, dtype=np.float64)
            for wt, (vec, _) in zip(weights, msgs):
                acc += float(wt) * vec
            out[node] = acc
        return out, max_defect
