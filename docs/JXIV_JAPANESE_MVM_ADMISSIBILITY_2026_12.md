# 分散微小ベクトル通信における三段階許容性判定：$\mathrm{St}(k,D)$ 幾何制約・ゲージ自由度・ゼロコピー共有記憶の統合枠組み

**English Title:** *Three-Level Admissibility Gating in Distributed Micro-Vector Communication: Unifying $\mathrm{St}(k,D)$ Geometry, Gauge Resolution, and Zero-Copy Shared Memory*  
**著者:** Ariel H. García Traba（EinsofOS Independent Research / POLYDIM Research Initiative, アルゼンチン）  
**連絡先:** `polydim.einsof@gmail.com` | **ORCID:** `0009-0001-2787-6067` | **日付:** 2026年12月3日

---

## 要旨（Abstract）
分散小規模ベクトルモデル群（MVM）間で潜在表現を直接受け渡す際、送信側の計算や多様体制約が成立しても、受信側の意味解釈が保たれるとは限らない。本稿は、中間表現（`.mth`）のコンパイル可能性、Stiefel 多様体 $\mathrm{St}(k,D)$ 上の幾何学的妥当性、受信側の意味保存を明確に分離する三段階許容性判定（`PmtpAdmissibilityGate`）を定式化する。$\mathrm{St}(1,2)$ 回転および $O(k)$ ゲージ自由度の反例により前二者から第三者が導けないことを示し、正規ゲージ固定と Grassmann 商空間 $\mathrm{Gr}(k,D)=\mathrm{St}(k,D)/O(k)$ による解決、尺度分離型リーマン最適化、ネイティブ $O(1)$ ループコンパイル、および 16 種標準ハーネス（`trust_remote_code=False`）における対称的実証境界を報告する。

**キーワード:** 分散推論、微小ベクトル通信、スティーフェル多様体、ゲージ自由度、意味保存

---

## 1. 序論
- 1D 自然言語直列化による Shannon DPI ボトルネックと、C2C / LatentMAS 等における無条件注入の意味崩壊リスクを整理。
- 英語既報（Zenodo `10.5281/zenodo.21209973`, HAL `hal-05847496v1`）を明示引用しつつ、Jxiv 初出の未発表新規性として **MVM 通信の三段階許容性判定・ゲージ解決・尺度分離リーマン更新・$O(1)$ ループコンパイル** を提示。

## 2. 三段階許容性判定とゲージ自由度（定理 34）
- **Gate 1:** 有限値・`.mth` / PMTP 仕様適合。
- **Gate 2:** $\|R(X)^\top R(X) - I_k\|_\infty \le \varepsilon_{\mathrm{St}}$。
- **Gate 3:** $d(f_r(R(X)), y_{\mathrm{intended}}) \le \varepsilon_{\mathrm{sem}}$。
- **反例（`tests/test_admissibility_gate.py` 検証済）:** $\mathrm{St}(1,2)$ の $90^\circ$ 回転 $Q \in O(2)$ および $U \mapsto UQ\ (Q \in O(k))$ 座標入替。`basis_fixed` と `grassmann_quotient`（$\mathrm{Gr}(k,D)=\mathrm{St}(k,D)/O(k)$）の分離により解決。

## 3. 実装・最適化・標準ハーネス
- `PmtpShmBus` (`SipHash-2-4`) + UTF-8 フォールバック (`pmtp/pmtp_channel.py`)。
- `riemannian_step_with_decoupled_scale` (`pmtp/pmtp_riemannian_stiefel.py`): $Q \in \mathrm{St}(D,r)$ への weight decay 禁止、尺度因子のみ減衰、接空間モーメント輸送。さらに `fp32` LoRA 向けに prompt マスク付き CoT 学習 (`train_riemann_lora_fp32`) を統合し、回答のみ学習による思考連鎖短絡崩壊を回避する。
- **残差混合フックの Lipschitz 上界（命題 T-LIP）:** $W \in \mathrm{St}(D,D)$ に対する残差混合 $h_{\text{blend}}(\alpha)=(1-\alpha)h + \alpha h W$ の相対摂動は $\|h_{\text{blend}}(\alpha)-h\|_2 / \|h\|_2 \le \alpha \|W - I_D\|_2$ で上界付けられるため、許容相対ドリフト $\delta_{\max}$ に対し $\alpha \le \alpha_{\max} = \delta_{\max} / \|W - I_D\|_2$ を強制する (`compute_stiefel_lipschitz_bound`)。
- `mthc.py` `REPEAT=5000` ネイティブ x86_64 ループ（`<16 KB`、`Exit Code 0`）。
- `standard_harness`（16 harnesses、`trust_remote_code=False`）。

## 4. 対称的実証境界（正・負）と図版
- **正:** 同一モデル KV-SHM (`-76%〜-81%` トークン、`-55%` 遅延)、`fp32` `<|mathesis|>` (`16.7%→46.7%`, `96.7%` 形式; Kaggle T4 `n=200` 拡張版では `base 70.0% → <|mathesis|> 74.0%`, `sham 64.0%`, `alpha=0.05` で `70.5%`、非直交ランダム制御 `38.5%` に対し Stiefel `alpha=0.15` は `54.5%` と `9.2x` 低ドリフト)、`mthc.py` `REPEAT=5000` (`<16 KB`, `Exit Code 0`)、`130 passed, 2 skipped`。
- **負:** 未整列 `bf16` C2C (`36.7%` vs `55.0%` vs `78.3%`, `-41.7` pts)、未学習フック (`83%=83%`)、`fp16` トリガ (`0%`)、尺度非分離 Stiefel-LoRA/OFT (`12%`/`2%` vs `24%`)、CoT 抜きの `####` 直接教師あり `fp32` LoRA による思考連鎖短絡崩壊 (`4.0%`/`2.5%` vs `base 70.0%`)。
- **組込図版:** `docs/figures/graph_03_stiefel_isometry.png`。

## 5. Jxiv 投稿規程（Sec. 1–3）必須開示事項
- **謝辞・研究資金:** 自己資金（外部公的助成なし）。独立監査協力者（Rafael Loré 氏、Priyansh Pareshkumar 氏）へ謝辞。
- **利益相反（COI）:** 利益相反なし。
- **倫理的配慮:** 公開データセット・計算機実験のみ（ヒト・個人情報・動物実験なし）。
- **生成AI利用開示:** 著者の監督下でローカル推論ノードおよび AI 支援ツールを推敲・整合性監査に使用。最終検証と全責任は著者が負う。
- **データ・コード公開:** [`AI_DISCOVERY_BENCHMARK_INDEX.json`](../AI_DISCOVERY_BENCHMARK_INDEX.json) / `https://github.com/AGT1973/POLYDIM_EinSof`。
