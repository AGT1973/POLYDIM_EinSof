# POLYDIM / EinsofOS（项目技术概览）

> **状态声明：** 本仓库为独立研究原型（Ariel H. García Traba，MIT 协议）。Zenodo/OSF 预印本均未经外部同行评审；PostgreSQL 16 仅作为本地实验指标存储，并非形式化定理证明器。所有实测数据、边界与反例以 [`CLAIMS.md`](CLAIMS.md) 与 [`BENCHMARKS.md`](BENCHMARKS.md) 为准。

## 一、公开预印本与源代码归档

| 平台 | 标识符 | 链接 |
|---|---|---|
| **Zenodo 预印本（主稿，未经同行评审）** | `10.5281/zenodo.21209973` | https://doi.org/10.5281/zenodo.21209973 |
| **Zenodo 基础预印本（2026-11-11）** | `10.5281/zenodo.21136742` | https://doi.org/10.5281/zenodo.21136742 |
| **OSF 预印本存档** | `osf.io/za3s7` | https://osf.io/za3s7 |
| **Software Heritage 源码快照** | `swh:1:snp:bdea78b37132a4bd6b67049805cbb6d4472ec2cd` | https://archive.softwareheritage.org/swh:1:snp:bdea78b37132a4bd6b67049805cbb6d4472ec2cd;origin=https://github.com/AGT1973/POLYDIM_EinSof |
| **ORCID 档案** | `0009-0001-2787-6067` | https://orcid.org/0009-0001-2787-6067 |
| **Hugging Face 模型组织** | `Polydim-Einsof` | https://huggingface.co/Polydim-Einsof |
| **GitHub 主仓库** | `AGT1973/POLYDIM_EinSof` | https://github.com/AGT1973/POLYDIM_EinSof |

## 二、数学边界说明

1. **Stiefel 流形包含关系：** 当 $k > 1$ 时，$\mathrm{St}(k, D) = \{W \in \mathbb{R}^{D \times k} : W^\top W = I_k\} \subset (S^{D-1})^k$，仅在 $k = 1$ 时退化为单个单位超球面 $S^{D-1}$。
2. **子空间等距而非全域无损：** 当 $k < D$ 时，$W \in \mathrm{St}(k, D)$ 仅在 $k$ 维子空间内保持范数不变，而非对 $\mathbb{R}^D$ 无损。
3. **JSON 与共享内存的真实差异：** Python 中 `float64` 数组的 JSON 往返可精确保留二进制位（无数值精度损失）；使用共享内存 `PMTP`（*Phantom Memory Transfer Protocol*）的价值在于减少文本膨胀、解析 CPU 开销及并提供跨进程 `SipHash-2-4` 校验与只读 DLPack 接口。
4. **标准数值线性代数精度：** 采用 QR / Newton-Schulz 五阶 / QDWH 极分解与 Neumaier 补偿求和，在 FP64 下实现 $\|W^\top W - I_k\|_\infty \le 10^{-15}$ 属于标准的 IEEE-754 数值稳健性。

## 三、本地中立基准实测（`benchmarks/benchmark_ipc_neutral.py`）

测试环境：Windows 11（`Python 3.15.0`, `NumPy 2.5.4`），$D = 4096$ `float64`（`32,768` 字节），预热 `20` 次后统计 `200` 次读写，吞吐量按真实读写字节 $2 \times \text{bytes} / t_{p50}$ 计算（已撤回旧稿中 `4,023×` 与 `229.88 GB/s` 声明）：

| IPC 方式 | `p50` (µs) | `p95` (µs) | `p99` (µs) | 有效读写吞吐 (GB/s) | 相对 JSON TCP |
|---|---:|---:|---:|---:|---:|
| `json_tcp_loopback` | 9,438.05 | 11,708.10 | 14,313.17 | 0.0069 | 1.0× |
| `pickle_bytes` | 66.85 | 131.63 | 205.62 | 0.9803 | 141.2× |
| `raw_multiprocessing_shm`（无校验） | **14.50** | 17.50 | 38.03 | **4.5197** | **650.9×** |
| `pmtp_shm_seqlock_nomac` | 117.35 | 228.73 | 434.72 | 0.5585 | 80.4× |
| `pmtp_shm_mac_seqlock`（`SipHash-2-4`） | **169.30** | 273.40 | 424.25 | 0.3871 | **55.7×** |

## 四、学术引用（BibTeX）

```bibtex
@misc{garciatraba2026polydim,
  title     = {Dimension Is All You Need: Subspace Isometric Shared-Memory Tensor IPC on St(k, D)},
  author    = {Garc{\'i}a Traba, Ariel H.},
  year      = {2026},
  month     = {dec},
  publisher = {Zenodo (Self-Archived Working Preprint)},
  doi       = {10.5281/zenodo.21209973},
  url       = {https://doi.org/10.5281/zenodo.21209973},
  note      = {Foundational deposit: 10.5281/zenodo.21136742; OSF: https://osf.io/za3s7; ORCID: 0009-0001-2787-6067}
}
```
