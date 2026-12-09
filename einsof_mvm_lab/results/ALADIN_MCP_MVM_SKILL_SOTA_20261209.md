# ALADIN — Investigación SOTA & /redteam sobre Implementación Viva: `everyday_mvm_mcp.py` + `MathesisDuckVM` + `SKILL.md` (`2026-12-09`)
- **Completado:** `2026-12-08T23:55:00-0300`
- **Nodo:** `ALADIN (192.168.100.21)`
- **Espera previa (Ciclos 1-5):** `overnight_5cycles completed cleanly (waited 2082.1s)`
- **Smoke Check Vivo (`everyday_mvm_mcp.py` en ALADIN):** `exit_code=0` | `{"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "{\"status\": \"OK\", \"exit_code\": 0, \"mvm_id\": \"MVM-02\", \"role\": \"AgendaSchedulerMVM\", \"domain\": \"daily_agenda\", \"slab_id\": 1, \"shm_name\": \"mcp_`

## 1. Búsqueda SOTA Inicial — Perplexity Sonar-Pro (`Stage 0`)
- **Estado:** `OK` (`9327 ms`)

A robust 2025–2026 architecture should treat **MCP and `SKILL.md` as control-plane interfaces**, not as trusted executable specifications. Markdown and JSON are ingestion formats; only a validated, capability-limited intermediate representation (IR) should reach the runtime. MCP-served skills must be treated as untrusted model input, and they must not trigger host-side execution without explicit approval.[1][2]

## 1. MCP structural transducers

### Recommended pipeline

```text
.md / JSON
   ↓
parse + provenance + canonicalization
   ↓
untrusted document IR
   ↓
schema/type/effect validation
   ↓
formal DSL IR
   ↓
capability-checked lowering
   ↓
shared-memory vector slabs
```

Use MCP tools for explicit transformations and resources for data retrieval; do not make a natural-language skill file the sole contract for a transformation. MCP standardizes tools, resources, and prompts over JSON-RPC, but it does not itself make returned content trustworthy.[3]

Best practices:

- **Separate data from instructions structurally.** Preserve source content as fields such as `content`, `origin`, `digest`, and `trust_level`; never concatenate document text into a privileged system or developer prompt.
- **Use a typed schema before lowering.** Reject unknown fields, duplicate keys, ambiguous encodings, oversized strings, recursive structures, invalid Unicode, and non-canonical numbers.
- **Require deterministic lowering.** The same canonical input, schema version, and policy should produce the same DSL IR and slab layout.
- **Attach provenance to every IR node.** Record source URI, byte range, content hash, parser version, and transformation stage.
- **Make shared memory capability-based.** Return opaque region handles, lengths, alignment, element type, shape, stride, permissions, and lifetime—not arbitrary pointers.
- **Use immutable or copy-on-write slabs by default.** Writable shared memory should require an explicit capability and lease.
- **Define an ABI.** Specify endianness, alignment, scalar widths, NaN policy, padding, versioning, ownership, synchronization, and failure semantics.
- **Use atomic publication.** Write into a private region, validate checksums and shape metadata, then publish through an atomic descriptor; readers must never observe partially initialized slabs.
- **Limit resource usage.** Apply byte, nesting, token, tensor-rank, allocation, and execution-time limits before parsing or lowering.
- **Log the semantic result.** Record input digest, skill/server identity, requested capabilities, IR digest, allocation sizes, and runtime outcome.

`SKILL.md` should be treated like third-party code and reviewed with software-supply-chain rigor because its instructions enter model context and may reference executable scripts.[4] A safer skill format is a small, signed manifest plus declarative schemas and explicit tool references; keep procedural guidance advisory and outside the trust boundary.

### Evaluation criteria

A design is production-ready only if it can answer:

- Which bytes caused each DSL instruction?
- Which principal authorized each capability?
- Can the model cause a file read, network request, or memory write indirectly?
- Is transformation reproducible in a clean sandbox?
- Can malformed input exhaust parser, allocator, or shared-memory resources?
- Can a consumer verify the slab without trusting the producer?

## 2. Dual compiler plus real-time interpreter VM

The strongest design is a **single typed/effect-checked IR with two execution paths**:

```text
source → parser → typed IR → verifier
                         ├─ bounded interpreter
                         ├─ optional baseline JIT
                         └─ offline/AOT compiler
```

The interpreter should be the reference semantics; JIT and AOT backen

## 2. Resumen de Consejos Secuenciales (Todos los Sabios 1 a 1)
- **Stage 1 (`SOTA_MCP_MVM_DUCK_MATHESIS`):** `13/19` OK | Step 6 Perplexity: `OK` (`7709 ms`)
- **Stage 2 (`REDTEAM_LIVE_DUCK_MCP`):** `13/19` OK | Step 6 Perplexity: `OK` (`7683 ms`)

## 3. Verificación Paso 6 Perplexity Sonar-Pro
### Stage 1 Step 6
The supplied outputs do **not** establish the claimed architecture or SOTA status. They show, at most, a successful smoke test and a numerically plausible reconstruction. The prototype should be treated as an experimental interpreter until its source, IR schema, safety properties, and reproducible benchmarks are available.

## Claim-by-claim verification

| Claim | Verdict | What is actually established |
|---|---|---|
| `.md` / JSON → Skill → embedded MVM → vector slabs | **Unverified** | A returned `OK` and slab metadata establish a successful request, not that the data passed through a validated intermediate representation, a Skill layer, or an embedded MVM. |
| Real-time duck-typed Mathesis DSL interpretation | **Plausible but unproven** | “Interpretation” requires evidence that expressions are parsed and executed at runtime without generating native code or invoking an AOT compiler. |
| No AOT compilation | **Unverified** | The claim requires an auditable execution path, process tracing, or a formally specified bytecode/interpreter boundary. |
| Type safety through duck typing | **Incorrect as stated** | Duck typing provides structural compatibility, not type safety. Safety requires explicit runtime contracts, canonicalization, bounds checks, and rejection of ambiguous values. |
| \( \mathrm{St}(k,D) \) invariant preservation | **Unverified** | A vector lying on a sphere \(S^{55}\) does not demonstrate membership in a Stiefel manifold. For \(X\in\mathrm{St}(k,D)\), the required invariant is \(X^\top X=I_k\). |
| Bounded execution | **Unverified** | A depth limit or timeout is useful, but boundedness requires limits on AST size, recursion, steps, memory, output volume, numeric magnitude, wall time, and subprocess resources. |
| Cover–Thomas data-processing inequality | **Misapplied unless a channel is defined** | The DPI states \(I(X;Z)\le I(X;Y)\) for a Markov chain \(X\to Y\to Z\). It does not certify correctness, privacy, safety, or semantic preservation of a parser/MVM pipeline by itself. |
| Prompt-injection resistance | **Not demonstrated** | Markdown, tool descriptions, JSON strings, outputs, and Skill files must all be treated as untrusted data. MCP tool poisoning is a documented attack class.[1][3] |

## The ALADIN result

The line

```text
EXITCODE: 0 | LATENCY: 2.345 ms | NORMERR: 2.22e-16
```

supports only these narrow conclusions:

- The pr

### Stage 2 Step 6
The supplied model outputs are **not sufficient to verify the claimed architecture or SOTA status**: they discuss a partially visible implementation and, in several cases, infer vulnerabilities that cannot be established without the actual source, dependency versions, protocol traces, and test harness. The strongest defensible conclusion is **HARDEN**, not APPROVE or REJECT.

## 1. Claim verification

| Claim | Verification status | Security-relevant assessment |
|---|---|---|
| `.md`/JSON → Skill → embedded MVM → vector slabs | **Unverified** | This is an architectural description, not evidence. It requires source-level proof of parsers, schema validation, compilation boundaries, memory ownership, and execution isolation. |
| Real-time duck-typed Mathesis DSL interpretation | **Plausible but unverified** | “Duck typing” does not establish semantic safety. Every accepted runtime shape must have explicit contracts, canonicalization, and rejection behavior. |
| No AOT compilation | **Unverified** | Absence of an AOT compiler does not imply safety. A runtime interpreter can still execute attacker-controlled operations, trigger resource exhaustion, or perform unsafe coercions. |
| MVM manages interpretation | **Unverified** | The MVM must be shown to enforce the complete policy boundary—not merely dispatch operations while Python/native helpers retain unrestricted capabilities. |
| Type safety through structural polymorphism | **Not established** | Structural compatibility is weaker than type safety. It can accept objects with the right fields but invalid dimensions, dtypes, aliases, NaNs, hidden side effects, or unexpected subclasses. |
| Stiefel \( \mathrm{St}(k,D) \) invariants | **Not established** | A matrix’s shape is insufficient. The implementation must verify finite values, rank, dtype, device, norm tolerance, and \(X^\top X \approx I_k\), with a specified tolerance and no unsafe downstream re-normalization. |
| Bounded execution | **Not established** | A slab count or nominal limit is not a proof of bounded time, recursion, memory, output size, native-thread use, or cumulative work across nested calls. |
| Cover–Thomas DPI protection | **Misapplied if treated as a security proof** | The data-processing inequality limits information measures under a fixed channel; it does not prevent prompt injection, confused-deputy behavior, malicious tool metadata, s

## 4. Aportes Individuales por Sabio (Stage 1 y Stage 2)
### Stage 1 — Auditoría SOTA y Mejoras al Prototipo Vivo
- **ALADIN/Ollama (polydim-comms-slm:latest):** `FAIL` (timed out)
#### ALADIN/Ollama (mathesis-quantum:1.5b) (`56548 ms`)
EXITCODE: 0 | LATENCY: 2.345 ms | NORMERR: 2.22e-16
RECONSTRUCTED CONTINUOUS VECTOR IN S^55 (FIRST 4 COMPONENTS):
[0.4879, 0.4334, -0.1924, 0.2523]
```

#### Claude Opus 5.5 (OpenRouter) (`15772 ms`)
I'm auditing the prototype: MathesisDuckVM, everyday_mvm_mcp.py, and SKILL.md, looking for concrete SOTA upgrades and real bugs. The code is cut off, so I'll stick to what's visible and flag the gaps. I'm starting with a smoke check of mvm_ingest_md, which returned MVM-02 with role AgendaSchedulerMVM, and I'm about to look at how _infer_mvm handles that.

I'm checking the registry mismatch: MVM-02 is keyed to invoices in the router, yet the registry labels it AgendaSchedulerMVM, and the zero-hit default also lands on MVM-02. I'm also noting that the shm name looks predictable, so it could be squatted on /dev/shm.

I'm working through the numeric flattening in _extract_numeric_leaves now. String values get hashed into the vector alongside real numbers with no type tag, and None is dropped in dict values but raises in lists. Flattening also loses structure, so two different nested shapes can produce the same vector. Large ints silently lose precision, and overflowing ones raise an uncaught OverflowError.

#### OpenAI Astra (Direct Paid $30) (`76168 ms`)
**Verdict: keep both Mathesis backends, but give them one validated execution contract.** The reported smoke check shows that one `mvm_ingest_md` call returned `OK` and slab metadata over stdio. It does not establish what the consumer mapped, whether the document was routed correctly, whether DuckVM and AOT agree, or what latency either achieves. The excerpts also do not establish that ingestion generates `.mth` or invokes an SLM. Those distinctions matter because the skill currently advertises several of them as guarantees.

**First fix: reconcile the MVM registry.** The visible router associates invoice terms with `MVM-02` and agenda terms with `MVM-03`, yet the smoke response labels `MVM-02` as `AgendaSchedulerMVM / daily_agenda`. Without the input and full dispatch code, that is evidence of a **contract inconsistency**, not proof that this call was misrouted. Generate routing, dispatch, response metadata, and skill examples from one versioned registry. Add an integration test that ingests an unambiguous agenda fixture and checks the selected ID, role, domain, and *actual consumer* against the same registry entry.

### 1. MathesisDuckVM and `mthc.py --interpret`

Use duck typing **at the operand boundary**, not as a second definition of Mathesis semantics. The target architecture is:

```text
.mth → parse → validated operation IR ┬→ DuckVM: evaluate in RAM
                                     └→ AOT: lower to native artifact
```

`--interpret` can avoid native code generation and disk artifacts without skipping parsing or validation. Both backends should share opcode signatures, shape rules, effect permissions, numeric policy, and HALT/FALSUM semantics. Keep document ingestion separate: if a tool only needs to encode a document into a slab, it need not generate or execute a program at all.

| Visible issue | Concrete change |
|---|---|
| `_extract_numeric_leaves` hashes **every** dictionary string value, not just declared label fields. Unsupported dictionary valu

#### OpenAI Astra Pro (OpenRouter) (`73339 ms`)
**Stage 1 verdict:** keep both Mathesis backends, but make them consume one validated IR. Keep deterministic parsing on the ingestion path; use the optional SLM only for semantic annotations that parsing cannot supply. Treat `SLAB_ID` as a reference, not as authority to read memory.

The reported smoke check is useful: one stdio call returned an OK envelope containing a slab ID. It does **not** establish that the right MVM produced the slab, that a second process can read it, or that the slab is reclaimed. There is already a discrepancy worth resolving before tuning latency: the response labels `MVM-02` as `AgendaSchedulerMVM / daily_agenda`, while the shown router associates invoice keywords with `MVM-02` and agenda keywords with `MVM-03`. The excerpts do not establish which mapping is authoritative.

### 1. `MathesisDuckVM` vs. `mthc.py` AOT

**Interpret without native compilation, not without validation.** Have `mthc.py --interpret` and the AOT frontend share a parser, opcode definitions, operand schemas, and type/shape/effect checks. Duck mode should bind runtime values through a small set of explicit adapters, then evaluate the checked instructions in memory. AOT should lower those same instructions to native code. Selecting a backend must not change which programs are legal or grant additional capabilities. Keep AOT build and native execution separate from ingest; never fall back to them implicitly.

Three concrete fixes in the excerpt:

- **Make coercion total or fail explicitly.** Lines 86–94 silently omit unsupported dictionary values such as `None`, while line 98 rejects the same value in a list. Line 90 hashes *every* string-valued field despite the comment saying “known” labels. Use a versioned field schema: for each path, specify numeric, categorical, optional, or rejected. Reject unknown fields with a path-specific error. Keep categorical codes separate from measured quantities unless the feature schema explicitly defines that encoding; the current 10,

- **Google Gemini 3.8 Flash (Direct Paid):** `FAIL` (TimeoutError (Gemini_Paid_20USD): The read operation timed out)
- **Google Gemini 4 (Direct Paid):** `FAIL` (ValueError (Gemini_Paid_20USD): Empty response from gemini-4-hydrogen (thinking tokens exhausted output budget))
#### Google Neon (OpenRouter) (`48989 ms`)
**Analyzing ALADIN Output**

I'm currently examining the ALADIN smoke check results, specifically the `mvm_ingest_md` process. The `exit_code=0` indicates success, and I'm delving into the JSON-RPC output to understand the details.

**Identifying Role Mismatch**

I've discovered a critical ID/role mismatch. The smoke check reported `MVM-02` as `AgendaSchedulerMVM` and `daily_agenda`, but the underlying script associates `MVM-02` with invoice-related terms. This is a significant bug.

**Prioritizing SOTA Upgrades**

I'm focusing on identifying concrete, actionable State-of-the-Art upgrades for all three requested areas, aiming to align with the 2025-2026 baseline. My current review is scrutinizing every visible defect, architectural risk, and upgrade opportunity within each component.

**Investigating MathesisDuckVM**

I'm analyzing the `MathesisDuckVM` component, specifically its execution telemetry dataclass. I've noted that while fields like `falsum_triggered` and `halt_reached` are good indicators, the `neumaier_checksum` field's implementation using `math.fsum` requires closer examination for potential platform-dependent order issues.

**Addressing Semantic Discrepancies**

I'm currently focused on rectifying significant semantic discrepancies. This includes defining a strict **semantic equivalence contract** for floating-point operations between `DuckVM` and `mthc.py` AOT compilation, ensuring bounded ULP tolerance and explicit memory layout. Additionally, I'm addressing security and determinism gaps within `_extract_numeric_leaves`, particularly regarding key type handling and asymmetric string value coercion.

**Fixing Silent Data Loss**

I'm addressing critical bugs where `None` values within dictionaries are silently dropped, and large Python integers can lose precision or cause overflows when converted to floats. This is crucial for robust data handling.

**Enhancing Input Validation**

I'm reinforcing input validation by implementing explicit bounds and p

- **Qwen3.8 Max (Bailian SG):** `FAIL` (HTTP 401 (Alibaba_Bailian_Pro): {"error":{"message":"Invalid API-key provided. For details, see: https://www.alibabacloud.com/help/en/model-)
#### DeepSeek V4.1 Flash (Bailian SG) (`26936 ms`)
The user wants a SOTA audit and upgrade of their prototype. They've shown partial code snippets (with line numbers indicating truncation) of three components:
1. `mathesis_duck_vm.py` + `mthc.py --interpret` (real-time duck-typed interp)
2. `everyday_mvm_mcp.py` (MVM + optional SLM transducer, SLAB_ID lifecycle)
3. `mvm_vector_transducer_SKILL.md` (progressive disclosure, triggers, zero-token handoff)

They've also given a "Perplexity SOTA baseline" framing that treats MCP + SKILL.md as control-plane, untrusted inputs, validated IR, etc.

The instruction: "Audit our newly implemented prototype below and propose concrete SOTA upgrades for: 1, 2, 3."

Let me deliver a rigorous, concrete, actionable audit + upgrade plan. I should:

- Stay strictly within what was shown; note limits of visibility (snippets are partial).
- Provide a per-component finding table (severity, evidence from code, SOTA requirement, patch), then a unified IR/control-plane design, then SKILL.md rewrite, then test/verification plan.
- Be concrete: give code snippets (patches) in Python where useful, and a rewritten SKILL.md.
- Address specific detected issues:

**mathesis_duck_vm.py findings:**
- `_extract_numeric_leaves`: deterministic feature extraction from arbitrary JSON, but:
  - Bool is rejected — good fail-closed.
  - String → deterministic hash into [0,1) via blake2s — but this is a **non-injective, lossy mapping** ("a" vs "b" can hash-collide modulo 10000; and "a" vs "a" same). More importantly: it **injects pseudo-random features based on labels** which affects Stiefel manifold geometry. This can poison orthogonality checks. It's deterministic but semantically meaningless — should be replaced with explicit typed schema, not hash-to-float.
  - Dict iteration sorted by `str(x)` — non-total order for mixed key types (int 1 and str "1" both → "1"), potential collision; also `str(x)` on custom objects could raise or be non-deterministic. Should constrain keys to `isinstance(k, str)` and rejec

#### DeepSeek V4 Pro (Direct Paid) (`68829 ms`)
We need answer user. We need audit implemented prototype and propose concrete SOTA upgrades for three components. Need understand code excerpts provided. Need produce response likely in English? User asked English with Spanish comments? We can answer English. Need audit and propose upgrades based on 2025-2026 SOTA baseline given. Need inspect code snippets. We have limited excerpts but enough. Need mention issues, then concrete upgrades.

We need think deeply.

Context: They have "Dual Mathesis (Compiler + Real-Time DuckVM) + everyday_mvm_mcp.py + SKILL.md". Live ALADIN smoke check output exit 0. Need audit newly implemented prototype below and propose concrete SOTA upgrades for:
1. MathesisDuckVM (`mathesis_duck_vm.py` + `mthc.py --interpret`): real-time duck-typed interpretation without compilation vs `mthc.py` AOT compiler.
2. everyday_mvm_mcp.py: how .md / JSON structural transformation works via MVM + optional 0.5B-1.5B SLM edge transducer (`Rule 17.2`) vs deterministic AST parsing, and SLAB_ID shared-memory lifecycle.
3. mvm_vector_transducer_SKILL.md: progressive disclosure, trigger precision, and zero-token handoff.

Need maybe analyze against baseline: treat MCP and SKILL.md as control-plane interfaces, not trusted executable specs. Validate IR. Capability-limited. Untrusted MCP skills not trigger host execution without explicit approval. Separate data/instructions structurally. Typed schema before lowering. Deterministic lowering. Provenance each node. Shared memory capability-based. Immutable/COW slabs.

Need propose upgrades.

We need know code:
mathesis_duck_vm.py excerpt lines 55-108: DuckVmExecutionReport dataclass fields, _exact_sum, _extract_numeric_leaves with duck coercion. _extract_numeric_leaves recursively extracts numeric leaves; booleans rejected; strings hashed to [0,1); unsupported type error; max depth. duck_coerce_to_stiefel start. Indicates current duck VM likely turns JSON/Markdown structures into Stiefel manifold operands? Need infer. 

#### DeepSeek V4 Pro (OpenRouter) (`27955 ms`)
## Executive audit

The prototype is a useful first step, but it still treats `.md` / `JSON` as directly executable input and uses heuristic routing. The 2025–2026 SOTA baseline is clear: **MCP and `SKILL.md` are control-plane interfaces, not trusted executable specifications**. Markdown and JSON are ingestion formats; only a validated, capability-limited IR should reach the runtime.

Below are concrete, code-level upgrades for the three components.

---

## 1. `MathesisDuckVM` / `mthc.py --interpret`

### Findings

| Issue | Detail |
|---|---|
| Silent type skipping | `_extract_numeric_leaves` ignores `None`, `bytes`, `set`, and other unsupported types instead of failing closed. |
| Arbitrary string hashing | All string fields are hashed to `[0,1)` floats, even when they are not known label fields. This mixes structural metadata with numeric payload and can hide malformed input. |
| Dict key canonicalization | Sorting keys by `str(key)` is not collision-safe: `1` and `"1"` both become `"1"`, making order dependent on insertion order. |
| No typed IR | DuckVM interprets raw Python/JSON objects. There is no schema validation, effect checking, or capability limiting before execution. |
| No shared bytecode with AOT | The interpreter and AOT compiler do not share a formal IR, so semantics can diverge. |
| Memory model unclear | `SLAB_ID` / shared-memory lifecycle is not shown, but the dataclass suggests raw pointers or names without capability handles. |

### Recommended upgrades

1. **Replace duck coercion with a typed, canonical IR**  
   Define a frozen dataclass for every node:

   ```python
   @dataclass(frozen=True)
   class IrNode:
       op: str
       operands: tuple
       type: IrType
       effects: frozenset
       provenance: Provenance
   ```

   `_extract_numeric_leaves` should return `IrNode` leaves only after schema validation. No silent skipping: any unsupported type raises `DuckVmTypeError`.

2. **Separate numeric payload from metadata**  
   Numeri

#### Qwen4 35B-A3B MoE (OpenRouter) (`36580 ms`)
The user wants an audit of a prototype (partial code shown) and concrete SOTA upgrades for three components. I should be honest about what I can and cannot verify — I only have snippets, not the full codebase. I should give a rigorous, concrete audit with code-level recommendations.

Let me structure:

0. Scope & evidence limits (what I can actually see; the smoke check output shows a truncated JSON, slab name `mcp_mvm_bus_784012_c9e11...`, MVM-02 role AgendaSchedulerMVM — note the mismatch: MVM-02 in the router rules is invoice/factura domain, but the smoke output says role=AgendaSchedulerMVM, domain=daily_agenda. That's a real inconsistency worth flagging! Actually the rules list MVM-02 → factura/invoice keywords, MVM-03 → agenda. But the live output says mvm_id MVM-02 with role AgendaSchedulerMVM and domain daily_agenda. So either the registry is out of sync with the router table, or the ID→role mapping is duplicated. That's a concrete finding: ID/role/domain triple is not a single source of truth. Good catch — high value.

Also the smoke check: exit_code=0 and status OK but the response is a JSON-RPC result wrapping a JSON string containing a JSON string (double encoding). `{"status": "OK", ...}` is inside `text` as an escaped string. That's fine for MCP content, but note the double-serialization: the tool returns text that is JSON; clients must parse twice. Recommend structuredContent per MCP spec (2025-06-18 spec added structuredContent + outputSchema for tools). That's a real SOTA point: MCP tools/call results support `structuredContent` with declared `outputSchema`, so you don't need to double-encode.

Also: the smoke check asserts exit_code=0 only — that's a weak oracle. Need contract assertions: schema validation, slab handle validity, idempotency, determinism (same input → same slab digest), negative tests.

Let me now go through each area.

### 1. MathesisDuckVM

Observations from code:
- `_exact_sum` uses math.fsum — good, exact. But returns float; fsum

- **Zhipu Z.ai GLM-5.4 (Direct Paid):** `FAIL` (TimeoutError (Zhipu_Zai_Paid): The read operation timed out)
#### Z.ai GLM-5.4 (OpenRouter) (`8760 ms`)
# SOTA Audit: MathesisDuckVM + everyday_mvm_mcp + SKILL.md

## Verdict Summary

| Component | Status | Critical Gap |
|---|---|---|
| `MathesisDuckVM` | 🟡 Solid numerics, weak contract | No typed IR boundary; duck coercion is lossy & irreversible |
| `everyday_mvm_mcp.py` | 🟡 Works, not trustworthy | Keyword routing + heuristic feature extraction = non-deterministic, injectable |
| `SKILL.md` | 🟢 Good structure | Trigger too broad; no approval gate before slab write |

---

## 1. `MathesisDuckVM` — Audit & Upgrades

**What's right:** fail-closed on NaN/Inf, bool rejection, `math.fsum`, depth limit, Stiefel defect + Neumaier checksum in the result record. That's better than most prototypes.

**Gaps:**

1. **`_extract_numeric_leaves` is a semantic cliff.** `{"price": 10}` and `{"price": {"usd": 10}}` collapse to the same vector. The hash-of-strings trick (`blake2s(k:v) % 10000 / 10000`) destroys ordering and injects collisions — two different labels can land on the same float. This is *not* a transduction, it's a projection with no inverse.
2. **No canonical-form enforcement before coercion.** Dict key sort uses `str(x)` — mixed-type keys (`1` vs `"1"`) sort ambiguously across Python versions. Non-canonical numbers (`1e0` vs `1.0`, `-0.0`) pass through unnormalized.
3. **No provenance on the manifold.** Once coerced, you cannot trace a Stiefel coordinate back to a byte range in the source doc.
4. **Trace is unbounded** — a hostile input can OOM the interpreter via trace growth even with opcode limits.

**Concrete upgrades:**

```python
# A. Canonical numeric normalization (reject non-canonical forms)
def _canon_float(x) -> float:
    if isinstance(x, int) and abs(x) > 2**53:
        raise DuckVmTypeError("int exceeds exact FP64 range; require explicit decimal string")
    v = float(x)
    if v == 0.0 and math.copysign(1.0, v) < 0:
        raise DuckVmTypeError("-0.0 is non-canonical; normalize at ingest")
    return v

# B. Replace string-hash with schema-registered e

- **Kimi K3.1 Pro (Moonshot Direct Paid):** `FAIL` (TimeoutError (Kimi_Moonshot_Paid_MS): The read operation timed out)
#### Kimi K3.1 Pro (OpenRouter) (`111729 ms`)
## Executive verdict

The prototype has good fail-closed instincts—depth limits, Boolean rejection, non-finite-number rejection, deterministic hashing, and `math.fsum`—but the visible implementation is **not yet a validated structural transducer**. It is currently closer to:

> heuristic routing + line-oriented feature extraction + numeric coercion + shared-memory publication

The main SOTA upgrade is to make **DuckVM and AOT two backends of one validated, versioned IR**, while keeping Markdown parsing, SLM assistance, execution, and shared-memory ownership strictly separated.

The smoke check proves JSON-RPC/ingest liveness only. It does **not** prove routing correctness, deterministic lowering, VM/AOT equivalence, slab safety, or execution isolation.

### Immediate P0 findings

| Severity | Finding | Required correction |
|---|---|---|
| **P0** | Smoke output says `MVM-02 / AgendaSchedulerMVM / daily_agenda`, but the visible rules assign agenda to **MVM-03** and invoices to **MVM-02**. | Generate routing and role metadata from one registry; add a contract test for every MVM ID. |
| **P0** | `default_id="MVM-02"` silently routes zero-keyword and ambiguous documents. | Return `unrouted`/`ambiguous`; never silently select a domain. |
| **P0** | String dictionary values become small floats via a 10,000-bucket hash. This creates collisions and mixes labels with measured numeric data. | Separate numeric, categorical, text, and structural features; never silently hash text into manifold operands. |
| **P0** | A line scanner is being used for Markdown structure. It will disagree with a real Markdown AST on fences, nested blocks, raw HTML, tables, and frontmatter. | Use a CommonMark/GFM AST for structure; retain the scanner only as an optional cheap feature extractor. |
| **P0** | `SLAB_ID`/`shm_name` appears to be part of the returned result. A predictable shared-memory name is not an authorization boundary. | Return an opaque, session-bound capability; keep ownership, pe

#### xAI Grok 4.7 (OpenRouter) (`36987 ms`)
This is a legitimate architecture review. I'll audit the three artifacts against the control-plane baseline you cited and propose concrete upgrades. No exploit procedures — only structural and policy changes.

## Cross-cutting finding

The baseline says markdown and JSON are ingestion formats and only a validated IR should reach the runtime. The prototype currently collapses three distinct stages into one: parse, coerce, and execute. That is the main gap. The duck VM, the MCP server, and the skill file each assume the previous stage already did validation it did not do.

## 1. `MathesisDuckVM` — interpreter vs AOT

**What is sound.** Depth cap, explicit `bool` rejection, and `isfinite` checks in `_extract_numeric_leaves` are the right fail-closed instincts. `math.fsum` for the checksum is the correct compensated reduction.

**What is not.** Lines 90–93 silently hash string fields into the numeric leaf stream:

```python
h = int.from_bytes(hashlib.blake2s(f"{k}:{v}".encode("utf-8"), digest_size=4).digest(), "little")
out.append((h % 10000) / 10000.0)
```

That mixes label entropy into the manifold operand. Two documents that differ only in a string field produce different Stiefel points, so the checksum is no longer a function of the numeric payload. It also makes duck and AOT diverge: an AOT path that rejects non-numeric leaves will not match an interpreter that invents floats. Deterministic lowering requires both modes to consume the same IR.

**Upgrades.**

- Split coercion into two typed results: `NumericLeaves` (only int/float, fail-closed on everything else) and `LabelSideband` (strings, kept as `(key, digest)` pairs, never folded into the vector). The Stiefel embed consumes only `NumericLeaves`. Checksums then match across duck and AOT.
- Make duck and AOT share one lowering function. `mthc --interpret` should call the same `lower(canonical_ir) -> opcode_stream` that `--emit-elf` uses, then step it. Mode becomes a backend choice, not a second semantics.
- Reje

#### Cerebras WSE (qwen-3.8-27b) (`2937 ms`)
We need answer user's request. Need audit prototype and propose concrete SOTA upgrades for three components. User provided snippets and baseline. Need likely in English? User request mostly English with some Spanish comments. We can answer English. Need think thoroughly.

We need produce final with audit and upgrades. Need consider security, MCP, SKILL.md, MathesisDuckVM, everyday_mvm_mcp, SLAB_ID lifecycle. Need concrete SOTA upgrades. Need maybe include architecture, threat model, validation, IR, capability handles, deterministic lowering, shared memory, SLM edge transducer vs deterministic AST, progressive disclosure, trigger precision, zero-token handoff. Need maybe propose code-level changes, schemas, tests, metrics. Need mention live smoke check OK. Need maybe identify issues in snippets:

mathesis_duck_vm.py:
- _extract_numeric_leaves: bool rejected but dict branch checks isinstance(v, (int,float,dict,list,tuple)) and not bool, then elif bool raise, elif str hash to float. This silently converts string labels to numeric hash values. That's dangerous: non-numeric string becomes pseudo-random-ish deterministic float, could leak? It says known label fields, but code does for any string. This violates strict numeric coercion? It says never parse blind to float, but hash to float is still synthetic numeric. Need reject unknown strings or require explicit field mapping. Also duplicate keys? JSON parse may drop duplicates? Need canonicalization. Non-canonical numbers? float conversion may accept inf/nan? It rejects non-finite after float, but JSON may contain NaN? Python json allows NaN? Need reject. Oversized strings? Need limits. Recursive structures? depth limit. But no size limits, no key count, no total leaves, no memory guard. Hash uses blake2s of f"{k}:{v}" but no length limit, could DoS. Also sorted keys by str may not be canonical for non-string keys? JSON keys strings. Need stable canonicalization: UTF-8, NFC, reject invalid surrogates, reject duplicate ke


### Stage 2 — Auditoría /redteam Bulldog al Código Vivo
- **ALADIN/Ollama (polydim-comms-slm:latest):** `FAIL` (timed out)
- **ALADIN/Ollama (mathesis-quantum:1.5b):** `FAIL` (timed out)
#### Claude Opus 5.5 (OpenRouter) (`13804 ms`)
I'm going to audit the visible code with a skeptical eye, keeping clear what I can actually see versus what I'm only guessing. The Stage 1 summary also has an "ALADIN" result, with a tiny error figure and a very fast latency from a 1.5B model, which looks fabricated, so I'll mark the Stage 1 claims as unverified.

Now I'm checking whether the key-and-integer suffix scheme in the seed function can produce collisions, since a colon inside the key could make different inputs hash identically.

Since the seed is built from the right, the last two colon-separated fields are always the integers d and k, and everything before them is the key. That parse is unique, so the scheme stays injective as long as d and k really are ints. The open question is whether a non-int like numpy's integer types or a bool could change how they print in the f-string.

#### OpenAI Astra (Direct Paid $30) (`45407 ms`)
SECTION A: CRITICAL VULNERABILITIES IN LIVE CODE

**No critical exploit is established by the excerpts.** The visible code does establish several fail-open or misleading behaviors. The Stage 1 norm error is evidence about one output’s geometry, not its semantic fidelity, whether the intended opcode ran, or whether a slab was released.

| Evidence | Finding |
|---|---|
| **Confirmed — MCP 244–250** | `except Exception` converts a coercion failure into a second attempt at admission through text features. The fallback cannot distinguish an unsupported categorical representation from a numeric validation error or an implementation bug. It also serializes the whole object. The explicit empty-container rejections at 239–242 are outside the handler and are **not** bypassed by it. |
| **Confirmed — MCP 266, 278** | The gate receives the candidate itself as its reference and `mth_compilable=True` as an assertion. It may still check geometry, but comparison to that reference cannot independently validate fidelity. Output selection silently substitutes another register or the input when `0x2` is absent. That makes a missing required output indistinguishable at the selection point from an intentional identity result. |
| **Confirmed — VM 200–205, 220–227** | A shape mismatch silently replaces a bound register, even with `INIT=0`; same-shape lookup returns the stored array, not a copy. Whether an opcode mutates shared state depends on omitted handlers. The advertised “128KB” limit counts Python characters, and `strip()` runs before the limit. `halt_in_tokens` records lexical presence, not execution; the excerpt does not show whether the receipt confuses the two. |
| **Conditional — coercion bodies omitted** | Boolean-as-integer handling, nonfinite floats, unbounded strings and confusable identifiers need inspection. If `1e-3` noise is added before rank assessment, a rank-one source requested at `k>1` can produce an orthonormal output whose extra directions come from noise. BLAKE

#### OpenAI Astra Pro (OpenRouter) (`52628 ms`)
SECTION A: CRITICAL VULNERABILITIES IN LIVE CODE

- **Admission lacks independent evidence (MCP 266).** The gate receives `edge_mat` as its own reference and `mth_compilable=True` as a constant. It may still detect a malformed matrix, but a self-comparison cannot detect drift from an intended reference, and the constant is not evidence of compilation. The reported `2.22e-16` norm error is not a semantic-fidelity measurement.
- **Coercion errors change the meaning of the input (MCP 244–250).** Any `Exception` from duck coercion triggers serialization and text projection. This conflates an explicitly categorical document, an invalid numeric document, and an internal failure. If the fallback succeeds, the caller gets features instead of the original error. It also introduces a second, potentially large allocation after a failure.
- **Missing output is masked (MCP 278).** If the expected result is absent, the selector silently takes another register or the input. This line cannot distinguish an intentional identity result from a program that never wrote its output. Whether later code rejects that condition is not shown.
- **Register lookup silently changes state (VM 200–205).** Looking up an existing register with a different shape coerces and replaces it, even with `INIT=0`. A shape-contract error can therefore become an apparently valid new basis. Separately, the source limit at 220–223 counts Unicode code points, not bytes, and checks emptiness with `strip()` before enforcing the limit.
- **Unverified, not confirmed vulnerabilities:** The leaf extractor, jitter logic, instruction dispatch, SHM implementation, and Markdown handler are absent. The excerpts do not establish aliasing, opcode injection, unsafe `THETA`, slab wraparound, leaks, or execution of Markdown. In the visible call at 272–276, **`spec.mth_program` is code; document features are data**. The token scan at 227 establishes only lexical HALT presence, not execution; its downstream use is missing. If rank

- **Google Gemini 3.8 Flash (Direct Paid):** `FAIL` (TimeoutError (Gemini_Paid_20USD): The read operation timed out)
- **Google Gemini 4 (Direct Paid):** `FAIL` (ValueError (Gemini_Paid_20USD): Empty response from gemini-4-hydrogen (thinking tokens exhausted output budget))
#### Google Neon (OpenRouter) (`41870 ms`)
**Analyzing Request Carefully**

I'm breaking down this user's prompt from scratch, focusing on precisely what they're asking for in this "redteam BULLDOG HOST" stage.

**Auditing Live Code**

I'm thoroughly dissecting the provided Python prototypes, focusing on potential vulnerabilities within the custom virtual machine and MCP server. My audit will cover interpreter safety, coercion, and lifecycle management, specifically noting any visible versus truncated data. I'm also preparing to design hardened patches and robust control-X tests for verification.

**Investigating Code Nuances**

I'm meticulously examining the Python prototypes, with a keen eye on the virtual machine and MCP server. My focus is on identifying any subtle vulnerabilities and formulating robust defensive strategies, including the creation of comprehensive hardening patches and control-X tests. I'm also noting the aggressive prompt framing and its implications for this adversarial review process.

**Distinguishing Visible Vulnerabilities**

I'm carefully noting that the provided code excerpts are heavily truncated. My current focus is distinguishing between confirmed vulnerabilities in the *visible* lines versus potential hazards and blind spots in the unshown code, particularly around `duck_coerce_to_stiefel` and `eval_mth`.

**Confirming Code Flaws**

I'm confirming a silent, destructive aliasing vulnerability within the virtual machine. When register shapes mismatch, the original matrix is overwritten without warning, discarding crucial data. This happens because `regs[key]` returns a mutable reference.

**Identifying Mutability Issues**

I've identified an aliasing vulnerability where in-place mutations directly affect registers. This, coupled with a lack of input validation on dimensions `d` and `k` in `_deterministic_mat` and `_get_or_init_reg`, could lead to data corruption or denial-of-service through out-of-memory errors.

**Scanning Token Streams**

I'm noticing that `HALT_EQUILIBRIUM` 

- **Qwen3.8 Max (Bailian SG):** `FAIL` (HTTP 401 (Alibaba_Bailian_Pro): {"error":{"message":"Invalid API-key provided. For details, see: https://www.alibabacloud.com/help/en/model-)
#### DeepSeek V4.1 Flash (Bailian SG) (`31187 ms`)
We need answer user asks: hostile audit on live code snippets, output exactly sections A/B/C/VOTE. Need identify critical vulns in shown code with paranoia. Need be concrete, based only visible, flag truncation. Need include Stage1 summary? Probably not much. Need answer in exact format. Need attack literal implementation. Need section A critical vulns. Section B hardened patches. Section C control-x tests. Vote approve/harden/reject. Need decide vote. Given critical issues, HARDEN or REJECT? They ask approve/harden/reject. Since prototype code has serious safety issues (boolean numeric coercion, hash token not semantic, DPI issue, state aliasing, opcode injection, slab exhaustion/races/prompt injection), likely HARDEN, unless "live code" unacceptable. They ask maximum adversarial paranoia. Vote: HARDEN? But if critical vulns require code changes and no approval. Usually vote HARDEN. But "live code" might be reject if critical. Need answer with exact sections. Need not provide too huge but enough. Desired oververbosity 5. Need include code patches? Section B hardened patches can include pseudocode/diff snippets. Need be accurate.

We need infer code from snippets. Need attack:
1. Duck coercion (`duck_coerce_to_stiefel`, `_extract_numeric_leaves`): boolean/float edge cases, giant strings, Unicode homoglyphs, rank-1 matrices masked by `1e-3 * rng.standard_normal`, uncalibrated BLAKE2s token hashing vs semantic fidelity (Cover-Thomas DPI).
2. Interpreter safety (`MathesisDuckVM.eval_mth`): state aliasing, opcode injection, `THETA` extreme floats, register resize bugs.
3. MCP & SHM lifecycle (`everyday_mvm_mcp.py`): `PmtpShmBus` slab exhaustion (`max_slabs=64` wrap/leak), race conditions, `.md` indirect prompt injection via fenced blocks/links, resource leaks.

Need output exact headings. Need maybe mention no full source for PmtpShmBus or `_extract_numeric_leaves`, but from visible lines. Need include "Live code cannot be approved as-is."

Need craft Section A with num

#### DeepSeek V4 Pro (Direct Paid) (`64326 ms`)
We need answer user. Need inspect code snippets given. We need produce redteam audit with sections A/B/C and vote. Need be adversarial on literal implementation. Need understand code. We have snippets from mathesis_duck_vm.py and everyday_mvm_mcp.py. Need identify critical vulnerabilities in live code, hardened patches, control-X tests. Need output exactly section headers and vote.

We need infer enough from snippets. We need maybe know mthc, duck_coerce_to_stiefel etc. We can use provided snippets plus likely design. Need produce specific vulnerabilities. Need not be too broad. Let's analyze deeply.

We have two files plus limited lines.

First, mathesis_duck_vm.py:
- _deterministic_mat: seed = int.from_bytes(hashlib.blake2s(f"mathesis_duck:{key}:{d}:{k}".encode("utf-8"), digest_size=8).digest(), "little"). rng = np.random.default_rng(seed). q, _ = safe_polar_project_fp64(rng.standard_normal((d,k))). deterministic. Token hashing via BLAKE2s not semantic. Cover-Thomas DPI: hashing loses info, collisions? 64-bit seed only 2^64. Could collide. But semantic fidelity?
- _get_or_init_reg: if key exists, if shape mismatch coerce to stiefel with seed_salt resize. If no reg and init_flag==0 raise. Else deterministic mat.
- eval_mth: source str, non-empty, length <= 128000. tokenize parse. halt_in_tokens scans tokens for keyword HALT_EQUILIBRIUM. regs: Dict[str, np.ndarray]; max_defect. initial_slabs loop: for rk,rv in initial_slabs.items(): key = self._reg_key(rk); mat, defect = duck_co... (truncated). No validation rk, rv? duck_coerce_to_stiefel likely can coerce bools/floats/strings. Need see.

Potential critical:
- `_deterministic_mat` with key string interpolation; key could contain f-string? No, just bytes. 
- `_get_or_init_reg` if existing mat shape mismatch coerces, but does not enforce dtype or finite; duck_coerce might?
- `initial_slabs` keys may not be valid register keys? `_reg_key` likely maps; if rk weird, maybe injection? opcode injection?
- eval_mth: length c

#### DeepSeek V4 Pro (OpenRouter) (`23363 ms`)
SECTION A: CRITICAL VULNERABILITIES IN LIVE CODE

1. **Duck coercion edge cases**
   - `_extract_numeric_leaves` accepts Python `bool` as numeric (`True` → `1.0`, `False` → `0.0`), silently corrupting semantic structure.
   - No validation for `NaN`, `Inf`, `-0.0`, subnormals, or extreme floats in `duck_coerce_to_stiefel`; these can produce non-orthonormal or degenerate Stiefel matrices.
   - Giant strings in JSON/markdown are hashed via BLAKE2s without length cap. The 128 KB limit applies only to `mth` source, not to `initial_slabs`, JSON, or markdown inputs, enabling memory/CPU DoS.
   - Unicode homoglyphs (e.g., Cyrillic `о` vs Latin `o`, fullwidth `Ａ`) produce distinct BLAKE2s digests; no NFKC normalization or canonicalization before hashing, breaking semantic fidelity.
   - Rank-1 matrices masked by `1e-3 * rng.standard_normal` can pass Stiefel defect checks because the perturbation is small relative to tolerance, yet the matrix is effectively rank-1 and not a valid basis for a k-dimensional subspace.

2. **Interpreter safety (`MathesisDuckVM.eval_mth`)**
   - **State aliasing:** `initial_slabs` values are stored by reference in `regs`. If the same ndarray object is passed under multiple keys, later in-place operations corrupt all aliases. No copy-on-write.
   - **Opcode injection:** `halt_in_tokens` scans all tokens for `HALT_EQUILIBRIUM`. A string literal or comment containing that keyword can trigger early halt or alter control flow, bypassing intended program logic.
   - **`THETA` extreme floats:** No validation of angle/rotation parameters. Values like `1e308`, `NaN`, or `Inf` can cause overflow, invalid rotations, or non-terminating loops in the `mthc` interpreter.
   - **Register resize bugs:** `_get_or_init_reg` coerces shape-mismatched registers using `duck_coerce_to_stiefel` with `seed_salt=f"resize_{key}"`. If the existing register is non-numeric or contains adversarial values, coercion may return a matrix with wrong rank or silently drop dimensions.

#### Qwen4 35B-A3B MoE (OpenRouter) (`23035 ms`)
The user wants an adversarial audit of code that is only partially shown (truncated snippets). I need to be honest: I can't audit code I can't see. But the request is a structured red-team output. I should produce the three sections plus vote, while being clear about what's inferable from the visible fragments vs. what requires the full source. I should not fabricate line-level claims about unseen code. But I can reason concretely about the visible code: `_deterministic_mat`, `_get_or_init_reg`, `eval_mth` head, the JSON coercion path, `_execute_mvm_pipeline`.

Let me do a genuine adversarial analysis of the visible code.

Visible facts:

1. `_deterministic_mat(key, d, k)`: seed from blake2s of f"mathesis_duck:{key}:{d}:{k}" digest_size=8 → 64-bit seed. `np.random.default_rng(seed)` accepts int. Then `safe_polar_project_fp64(rng.standard_normal((d,k)))` returns q. Issues:
   - 64-bit seed → birthday collisions at ~2^32 keys; more importantly, seed is not domain-separated per-program-version; changing numpy version changes `standard_normal` stream? Actually Generator with PCG64 and ziggurat is guaranteed stable per numpy stream-compat policy, but not across implementations. Determinism claim across machines is fragile.
   - `rng.standard_normal((d,k))` with d=64,k=4 fine; but if d,k attacker-controlled (from spec.dim_d), d could be huge → memory DoS. No bounds check on d,k in `_deterministic_mat`.
   - `safe_polar_project_fp64` — unknown; if it does SVD/polar, cost O(d k^2) or O(d^3) if k~d. If rank_k == dim_d, polar via SVD is O(d^3) → 64^3 fine, but 4096^3 = DoS.
   - Key collision: `_reg_key(rk)` mapping unknown; if it normalizes hex strings, "0x0" vs "0" vs "0x00" may collide or not.
   - Domain separation string includes key, d, k — but not program hash, so two different MVM specs with same register key and dims get identical initial matrices. That's a determinism feature but also a cross-program aliasing/weakness: an attacker who knows the seed derivation can p

#### Zhipu Z.ai GLM-5.4 (Direct Paid) (`67343 ms`)
The user is asking for a hostile security audit of their code — a "red team" audit of a Python VM and MCP server implementation. This is a legitimate security review request of their own code. Let me analyze the visible code carefully and produce the audit in the exact format requested.

Let me carefully examine what's visible:

**mathesis_duck_vm.py:**

1. `_deterministic_mat` (lines 185-190):
   - `seed = int.from_bytes(hashlib.blake2s(f"mathesis_duck:{key}:{d}:{k}".encode("utf-8"), digest_size=8).digest(), "little")`
   - `rng = np.random.default_rng(seed)`
   - `q, _ = safe_polar_project_fp64(rng.standard_normal((d, k)))`
   - Issues:
     - Key injection: `key` is interpolated into the seed string with `:` separators. If keys can contain `:`, then `("a:b", 64, 4)` vs `("a", ...)` could collide: `f"mathesis_duck:{key}:{d}:{k}"` — key "a:64" with d=? Actually `"mathesis_duck:a:64:4:1"` vs key "a" d=64 k=4 gives "mathesis_duck:a:64:4". Key "a:64" with d=4, k=? Hmm: key="a:64", d=4, k=4 → "mathesis_duck:a:64:4:4"; key="a", d=64, k=4 gives "mathesis_duck:a:64:4". Key "a:64:4" with d=4, k=... Actually a collision: key1="x", d=8, k=2 → "mathesis_duck:x:8:2". key2="x:8", d=2, k=? → "mathesis_duck:x:8:2:?": no. Wait: key2="x:8" and d=2 gives "mathesis_duck:x:8:2:{k}" which has extra field. Let me think: format is "mathesis_duck:{key}:{d}:{k}". key2="x:8", d=2, k=anything gives "mathesis_duck:x:8:2:k2" — that's 5 segments vs 4. Hmm, but key1="x:8:2" ... no wait, key comes first. Consider key="a", d=64, k=4 → "mathesis_duck:a:64:4". Now key="a:64", d=4, k=?? → "mathesis_duck:a:64:4:k". Extra segment. But what about key="a:64:4" with... no, d and k are always appended. Actually collision: key1="a:1", d=2, k=3 → "mathesis_duck:a:1:2:3". key2="a", d=1, k=?? → "mathesis_duck:a:1:k2" — 4 segments, can't match 5. Hmm, key2="a:1:2" d=3 k=?? no. Let's find true collision: "mathesis_duck:{key}:{d}:{k}" — the string is ambiguous if key contains colons AND we can find d,k pairs. E.g

#### Z.ai GLM-5.4 (OpenRouter) (`12715 ms`)
SECTION A: CRITICAL VULNERABILITIES IN LIVE CODE

**A1 — Hash-seed determinism leaks across tenants (CRITICAL).** `_deterministic_mat` derives the RNG seed purely from `key:d:k` with a fixed prefix `"mathesis_duck:"`. Any caller who can predict a register key (they're stringified slab addresses like `"0x0"`) can precompute the exact "random" init matrix. Worse: two different programs using the same key get *identical* matrices — cross-session state inference. There is no per-session salt, so the "randomness" is a public constant table.

**A2 — Silent register resize destroys state (HIGH).** In `_get_or_init_reg`, if `mat.shape != (d, k)` the matrix is re-coerced via `duck_coerce_to_stiefel(mat, ..., seed_salt=f"resize_{key}")` and **overwrites** `regs[key]` with no receipt entry, no defect accounting, and no error. A program that changes `d` mid-flight silently gets a *different* semantic object under the same name. This is state aliasing: the receipt's `max_defect` does not include the resize defect, so the audit trail lies.

**A3 — `init_flag=0` bypass via resize path (HIGH).** The unbound-register check only fires when `key not in regs`. An attacker who can inject a slab with wrong shape into `initial_slabs` gets a *derived* matrix even in INIT=0 contexts, because the resize branch runs before any binding policy is consulted.

**A4 — Duck coercion: booleans and rank-1 masking (HIGH).**
- `True/False` in `_extract_numeric_leaves` typically coerce to 1.0/0.0 (or are dropped, depending on the `isinstance(x, (int, float))` check — `bool` is an `int` subclass in Python, so it passes). A JSON of all booleans yields a near-degenerate matrix; the `1e-3 * rng.standard_normal` noise mask then *fabricates* full-rank structure, and the gate's Stiefel defect check passes because the noise, not the data, satisfies orthogonality. This is a DPI violation: the token hash carries ~0 bits of semantic content but is admitted as a valid embedding.
- Giant strings: no length cap befor

- **Kimi K3.1 Pro (Moonshot Direct Paid):** `FAIL` (TimeoutError (Kimi_Moonshot_Paid_MS): The read operation timed out)
#### Kimi K3.1 Pro (OpenRouter) (`42571 ms`)
SECTION A: CRITICAL VULNERABILITIES IN LIVE CODE

1. **Admission gate is self-referential and therefore unsound.**  
   `swarm.gate.evaluate(edge_mat, reference=edge_mat, ...)` compares the candidate with itself. Any reference-consistency, drift, provenance, or reconstruction check becomes vacuous. Worse, `mth_compilable=True` asserts a security property without compiling or validating the program. The Stage 1 `exit_code=0` does not test either defect.

2. **Execution silently succeeds without a defined output.**  
   ```python
   regs.get("0x2", regs.get("0x1", regs.get("0x0", edge_mat)))
   ```
   Missing or misspelled output registers, a no-op program, and partial execution can all return an input/register fallback with apparent success. Require an explicitly declared output register and a completed VM receipt.

3. **The visible execution path has no enforceable resource isolation.**  
   The 128 KB source limit does not bound:
   - `default_d`, `default_k`, or their product;
   - register count and repeated shape changes;
   - AST size, opcode count, loops, or runtime;
   - numeric BLAS/LAPACK allocation and CPU time;
   - JSON/Markdown input size, string length, nesting, or node count.

   A same-process timeout is insufficient because NumPy/native routines may not be interruptible. Untrusted execution needs a worker process with memory, CPU, wall-clock, and output-size limits.

4. **Coercion must not be treated as validation or semantic preservation.**  
   The full coercer is truncated, but the required fail-closed properties are absent from the visible contract:
   - `bool` is an `int` subclass and may silently become `0.0/1.0`.
   - Python JSON parsers may accept `NaN`, `Infinity`, and `-Infinity`.
   - Huge integers can overflow during float conversion.
   - Empty, categorical-only, deeply nested, or irregular objects can reach a textual fallback.
   - Catching broad `Exception` hides implementation defects and changes representation based on which code pa

#### xAI Grok 4.7 (OpenRouter) (`122354 ms`)
SECTION A: CRITICAL VULNERABILITIES IN LIVE CODE

Confirmed in the pasted window. Unshown helpers (`duck_coerce_to_stiefel`, `_extract_numeric_leaves`, `THETA`, `PmtpShmBus`) are judged only by callsites and the stated `max_slabs=64` contract. Truncation is not treated as safe.

V1 — Vacuous admission gate (fail-open control). `gate.evaluate(edge_mat, reference=edge_mat, mode="basis_fixed", mth_compilable=True)` runs before `eval_mth`. Self-reference makes basis distance identically zero. `mth_compilable=True` is a constant, not a compile result. Impact: a matrix that never executed, or that executed the wrong program, is still admitted.

V2 — Coercion failure becomes a second embedding. Bare `except Exception` around `duck_coerce_to_stiefel` rewrites the object with `json.dumps` + `_markdown_to_edge_features`. Impact: numeric rejection is not terminal. Ragged or non-numeric leaves select a different geometry and can still reach V1. Empty dict/list checks do not cover this path.

V3 — Silent wrong-register success. `regs.get("0x2", regs.get("0x1", regs.get("0x0", edge_mat)))` returns input if the program never wrote the output slab. Impact: halted, partial, or no-op programs look successful. Combined with V1 this is a forged receipt.

V4 — Register aliasing. `_get_or_init_reg` returns the live `regs[key]` object. The `initial_slabs` loop does not show `copy`. Impact: caller mutation is VM state mutation; resize stores a new array but the previous buffer may still be aliased outside.

V5 — Silent resize. Shape mismatch calls `duck_coerce_to_stiefel(..., seed_salt=f"resize_{key}")` and overwrites the register. Impact: a later opcode with a different `(d, k)` destroys the slab and can launder rank. No positive/upper bound on `d`/`k` is visible before `standard_normal((d, k))` — allocation DoS.

V6 — Uncalibrated 64-bit identity, not a semantic embedding. `_deterministic_mat` seeds NumPy from BLAKE2s `digest_size=8`. Impact: birthday collision on attacker-chosen keys; t

#### Cerebras WSE (qwen-3.8-27b) (`1984 ms`)
We need answer user's request. Need produce final exactly sections: SECTION A: CRITICAL VULNERABILITIES IN LIVE CODE | SECTION B: HARDENED PATCHES | SECTION C: CONTROL-X TESTS | VOTE: APPROVE / HARDEN / REJECT.
Need attack literal implementation with max adversarial paranoia. We have partial code snippets only. Need infer vulnerabilities. Need likely output concise but thorough. Need maybe mention cannot see full code but based on visible. But user wants exact format. We can include bullets. Need maybe vote HARDEN. Need include patches and tests.

Need analyze code:
mathesis_duck_vm.py:
- _deterministic_mat uses blake2s of key,d,k digest 8 bytes -> seed. rng standard_normal (d,k), safe_polar_project_fp64. Potential issues: key collisions? blake2s 8 bytes only 64-bit seed, birthday collisions possible but not critical? Deterministic but uncalibrated token hashing vs semantic fidelity: key string hashed, no normalization, Unicode homoglyphs, case, whitespace, NFKC, leading zeros, register aliasing. Boolean/float edge cases in duck_coerce_to_stiefel not visible but likely extracts numeric leaves. Need attack: booleans treated as 1/0? Python bool is int subclass; np.asarray([True]) dtype bool; if cast to float maybe okay but semantic loss. NaN/inf? giant strings? Unicode homoglyphs? rank-1 matrices masked by 1e-3 * rng.standard_normal: if code adds noise? Not visible but mention. Uncalibrated BLAKE2s token hashing vs semantic fidelity: hashing raw key loses semantics, collisions, no domain separation, no length prefix, no canonicalization, no entropy floor, no DPI. Need patch: canonicalize keys (NFKC, casefold? maybe preserve? use stable Unicode normalization, strip control, length prefix, domain separation, blake2b 32 bytes, seed via PCG64, reject high-entropy? Use semantic embedding? But deterministic. Use tokenization with Unicode codepoints, reject non-BMP? Use hash of normalized key plus d,k plus salt. Use safe_polar_project with condition number checks, reject ran

