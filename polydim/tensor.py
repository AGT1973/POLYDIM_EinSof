# polydim/tensor.py
import ctypes
import logging
import math
from pathlib import Path
import sys
import numpy as np
import os as _os

_log = logging.getLogger(__name__)

# Ruta nativa — configurable via env var POLYDIM_LIBRARY.
# Filtra extensiones por plataforma (evita OSError: invalid ELF header en repos sincronizados).
_ENV_LIB = _os.environ.get("POLYDIM_LIBRARY", "").strip()
_BASE_DIR = Path(__file__).resolve().parent.parent

if sys.platform == "win32":
    _PLATFORM_CANDIDATES = [
        _BASE_DIR / "kernel_cpp_v26500.dll",
        _BASE_DIR / "prebuilt" / "kernel_cpp_v26500.dll",
    ]
elif sys.platform == "darwin":
    _PLATFORM_CANDIDATES = [
        _BASE_DIR / "libkernel_cpp_v26500.dylib",
        _BASE_DIR / "prebuilt" / "libkernel_cpp_v26500.dylib",
        _BASE_DIR / "libkernel_cpp_v26500.so",
    ]
else:
    _PLATFORM_CANDIDATES = [
        _BASE_DIR / "libkernel_cpp_v26500.so",
        _BASE_DIR / "prebuilt" / "libkernel_cpp_v26500.so",
    ]

_DEFAULT_LOCATIONS = [
    *([Path(_ENV_LIB)] if _ENV_LIB else []),
    *_PLATFORM_CANDIDATES,
]

_DLL_PATH = None
if _ENV_LIB:
    _DLL_PATH = Path(_ENV_LIB)
else:
    for loc in _PLATFORM_CANDIDATES:
        if loc.is_file():
            _DLL_PATH = loc
            break

_cpp_dll = None
_project_fn = None
_auto_load_failed = False


def _validate_pos_int(val: int, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, (int, np.integer)) or int(val) < 1:
        raise ValueError(f"{name} debe ser un entero positivo (>= 1), recibido {val!r}")
    return int(val)


def _bind_dll(path: Path):
    from pmtp.native_loader import load_verified_cdll
    dll = load_verified_cdll(path, strict=True)

    class _ConstView(ctypes.Structure):
        _fields_ = [("ptr", ctypes.POINTER(ctypes.c_double)), ("len", ctypes.c_uint64)]

    class _MutView(ctypes.Structure):
        _fields_ = [("ptr", ctypes.POINTER(ctypes.c_double)), ("len", ctypes.c_uint64)]

    dll._ConstView = _ConstView
    dll._MutView = _MutView

    fn = None
    for sym in ["polydim_sphere_project_v26500", "polydim_sphere_project_v26403", "polydim_sphere_project_v26402"]:
        if hasattr(dll, sym):
            fn = getattr(dll, sym)
            fn.argtypes = [_ConstView, _MutView]
            fn.restype = ctypes.c_int32
            break

    if fn is None:
        raise AttributeError(f"No se encontró símbolo de proyección esférica v26500 en {path}")
    return dll, fn


def _get_dll():
    global _cpp_dll, _project_fn, _DLL_PATH
    if _cpp_dll is None:
        if _ENV_LIB:
            env_path = Path(_ENV_LIB)
            if not env_path.is_file():
                raise FileNotFoundError(
                    f"Librería nativa POLYDIM_LIBRARY no encontrada: {env_path}"
                )
            _cpp_dll, _project_fn = _bind_dll(env_path)
            _DLL_PATH = env_path
            return _cpp_dll

        errors = []
        for cand in _PLATFORM_CANDIDATES:
            if not cand.is_file():
                continue
            try:
                _cpp_dll, _project_fn = _bind_dll(cand)
                _DLL_PATH = cand
                return _cpp_dll
            except (OSError, AttributeError) as exc:
                errors.append(f"{cand}: {exc}")

        if errors:
            raise OSError("Falló la carga de candidatos nativos POLYDIM: " + "; ".join(errors))
        raise FileNotFoundError(
            f"Librería nativa POLYDIM no encontrada para plataforma {sys.platform} en {_BASE_DIR}.\n"
            f"Establece la variable de entorno POLYDIM_LIBRARY con la ruta correcta."
        )

    return _cpp_dll

class Tensor:
    """
    Tensor de alta dimensión nativo de POLYDIM.
    Opera directamente sobre memoria contigua FP64 en la variedad Stiefel St(D, K) y S^(D-1).
    """
    def __init__(self, data: np.ndarray):
        raw = data if isinstance(data, np.ndarray) else np.asarray(data)
        if raw.dtype.kind not in ("f", "i", "u"):
            raise ValueError(f"Tensor requiere dtype numérico real (no complejo/bool/objeto), recibido {raw.dtype}")
        if raw.ndim not in (1, 2):
            raise ValueError(f"Tensor requiere arreglo 1D o 2D, recibido ndim={raw.ndim} shape={raw.shape}")
        if raw.size == 0 or 0 in raw.shape:
            raise ValueError(f"Tensor no admite dimensiones vacías, recibido shape={raw.shape}")
        arr = raw.astype(np.float64, copy=False)
        if not arr.flags["C_CONTIGUOUS"]:
            arr = np.ascontiguousarray(arr)
        self._data = arr

    @classmethod
    def from_numpy(cls, arr: np.ndarray) -> "Tensor":
        return cls(arr)

    @classmethod
    def ones(cls, d: int, k: int = 1) -> "Tensor":
        d_i = _validate_pos_int(d, "d")
        k_i = _validate_pos_int(k, "k")
        shape = (d_i,) if k_i == 1 else (d_i, k_i)
        return cls(np.ones(shape, dtype=np.float64))

    @classmethod
    def zeros(cls, d: int, k: int = 1) -> "Tensor":
        d_i = _validate_pos_int(d, "d")
        k_i = _validate_pos_int(k, "k")
        shape = (d_i,) if k_i == 1 else (d_i, k_i)
        return cls(np.zeros(shape, dtype=np.float64))

    @classmethod
    def randn(cls, d: int, k: int = 1, seed: int = None) -> "Tensor":
        """
        Genera tensor gaussiano estándar sin contaminar el estado RNG global de NumPy.
        Usa `RandomState(seed)` local cuando `seed` se especifica para reproducibilidad determinista.
        """
        d_i = _validate_pos_int(d, "d")
        k_i = _validate_pos_int(k, "k")
        shape = (d_i,) if k_i == 1 else (d_i, k_i)
        if seed is not None:
            if isinstance(seed, bool) or not isinstance(seed, (int, np.integer)):
                raise ValueError(f"seed debe ser entero o None, recibido {seed!r}")
            rng = np.random.RandomState(int(seed))
            return cls(rng.randn(*shape).astype(np.float64))
        rng_modern = np.random.default_rng()
        return cls(rng_modern.standard_normal(shape).astype(np.float64))

    @property
    def shape(self):
        return self._data.shape

    @property
    def d(self) -> int:
        return self._data.shape[0]

    @property
    def k(self) -> int:
        return 1 if self._data.ndim == 1 else self._data.shape[1]

    @property
    def nbytes(self) -> int:
        return self._data.nbytes

    def numpy(self) -> np.ndarray:
        return self._data

    def norm(self) -> float:
        if not bool(np.all(np.isfinite(self._data))):
            return float(np.linalg.norm(self._data))
        max_abs = float(np.max(np.abs(self._data)))
        if max_abs == 0.0:
            return 0.0
        if max_abs > 1e150 or max_abs < 1e-150:
            scaled = self._data / max_abs
            return max_abs * math.sqrt(max(0.0, float(math.fsum((scaled * scaled).ravel()))))
        return float(np.linalg.norm(self._data))

    def is_unit_norm(self, tol: float = 1e-10) -> bool:
        nrm = self.norm()
        return math.isfinite(nrm) and abs(nrm - 1.0) <= tol

    def project_sphere(self) -> "Tensor":
        """
        Proyecta el vector sobre la hiperesfera unitaria S^(D-1) usando el kernel nativo C++20
        cuando está disponible para la plataforma actual, o escalado FP64 compensado (Neumaier)
        multiplataforma (macOS/Linux/Windows).
        Garantiza preservación de norma con precisión < 1e-12.
        """
        global _auto_load_failed
        flat_in = np.ascontiguousarray(self._data.flatten(), dtype=np.float64)
        if not np.all(np.isfinite(flat_in)):
            raise ValueError("Input tensor contains NaN or Inf")
        if _ENV_LIB or (not _auto_load_failed and any(p.is_file() for p in _PLATFORM_CANDIDATES)):
            try:
                dll = _get_dll()
                n = len(flat_in)
                out = np.zeros(n, dtype=np.float64)
                cv = dll._ConstView(flat_in.ctypes.data_as(ctypes.POINTER(ctypes.c_double)), n)
                mv = dll._MutView(out.ctypes.data_as(ctypes.POINTER(ctypes.c_double)), n)
                rc = _project_fn(cv, mv)
                if rc != 0:
                    raise RuntimeError(f"Error nativo en proyección esférica (Status code: {rc})")
                return Tensor(out.reshape(self._data.shape))
            except (OSError, AttributeError) as exc:
                if _ENV_LIB:
                    raise
                _auto_load_failed = True
                _log.warning("Fallback a proyección esférica FP64 Neumaier tras fallo FFI opcional: %s", exc)

        # Fallback multiplataforma FP64 con refinamiento de segundo orden sobre S^{D-1}
        scale = float(np.max(np.abs(flat_in)))
        if scale == 0.0 or not math.isfinite(scale):
            raise ValueError("Zero vector cannot be projected onto unit sphere S^{D-1}")
        u = flat_in / scale
        sq_sum = 0.0
        comp = 0.0
        for val in u * u:
            fval = float(val)
            t = sq_sum + fval
            if abs(sq_sum) >= abs(fval):
                comp += (sq_sum - t) + fval
            else:
                comp += (fval - t) + sq_sum
            sq_sum = t
        norm_u = float(np.sqrt(max(0.0, sq_sum + comp)))
        if norm_u <= 0.0 or not math.isfinite(norm_u):
            raise ValueError("Failed to compute positive finite norm for sphere projection")
        proj = u / norm_u
        norm_p = float(np.linalg.norm(proj))
        if norm_p <= 0.0 or not math.isfinite(norm_p):
            raise ValueError("Failed Newton polish during sphere projection")
        proj = proj / norm_p
        return Tensor(proj.reshape(self._data.shape))

    def __repr__(self):
        return f"polydim.Tensor(shape={self.shape}, dtype=fp64, norm={self.norm():.6f})"
