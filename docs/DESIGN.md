# Design

Target design added after Gap sweep (`D-001`–`D-007`) and Design Review (`D-008`).

## Target Design (v1)

### 1. Components & Responsibilities
- **`rhp_agent.py` (Acquisition, `D-002`):** `find_and_download_all_pdfs()` stores each IPO in `IPO_Documents/RHP_<symbol>/`, enforces filename allowlist (`RHP.pdf`, `DRHP.pdf`, or extracted from `.zip`), and rejects `BAD_PAT` (`gid|corrigendum|addendum|annexure|notice|errata`).
- **`document_processor.py` (Parsing, `D-006`):** `process_pdf_with_pdfplumber()` reads `DROP_TOC_FILTER` (`false` = legacy TOC selection, `true` = 100% PyMuPDF Pass 1 scan up to `max_pages=900`). Pass 2 (`pdfplumber`) remains unchanged; Docling is deferred (`R-011`).
- **`chatbot_agent.py` (Indexing, `D-005`, `D-008`):** `process_and_store_document()` supports `COLLECTION_PREFIX` (default `""`, `"exp_base_"` / `"exp_hyb_"` / `"exp_parse_"` for eval, `"v2_"` for prod rebuild) and `INDEX_SPARSE` (`true`/`false`). Enforces `EXP_MODE=true` guard: raises `ValueError` if `EXP_MODE=true` and `COLLECTION_PREFIX` does not start with `"exp_"`.
- **`ipo_extractor.py` & `agents/tools.py` (Extraction, `D-003`):** `get_llm(purpose="extraction")` routes to verified Gemini Flash-Lite primary (`gemini-3.5-flash-lite` pending Slice 0 check) with 30s request timeout + retries. `extract_ipo_profile()` checks mandatory sections (`financial_summary`, `basic_info`); if any fail, it records `meta.llm_error` and skips caching to `ipo_analysis_cache/` and Supabase.
- **`api/retrieval.py` & `api/function_app.py` (Shared Retrieval & Prod Chat, `D-005`, `D-008`):**
  - `api/retrieval.py` holds module-level singletons (`QdrantClient`, `FastEmbedEmbeddings`, `SparseTextEmbedding("Qdrant/bm25")`, `flashrank.Ranker("ms-marco-MiniLM-L-12-v2")`), `retrieve_chunks()`, and the QA chain—imported by both `api/function_app.py` and `eval/run_eval.py`.
  - Config flags: `COLLECTION_PREFIX` (`""` | `"v2_"` | `"exp_*"`), `RETRIEVAL_MODE` (`dense` | `hybrid`; `dense` handles both unnamed legacy and named `exp_*`/`v2_*` dense vectors), `ENABLE_RERANKER` (`true` | `false`).
  - Temporary `/diag` and `/bench` routes removed from `api/function_app.py`.
- **`eval/` (Evaluation Harness, `D-004`, `D-008`):**
  - `eval/golden_set.json`: ~50 items (5 IPOs × ~10 items; ~40 `split: "tuning"`, ~10 `split: "holdout"`), drafted with `page_ref` (a list of 1-based PDF pages, so an answer repeated in two sections can cite both) and `status: "UNVERIFIED"`, then user-verified to `"VERIFIED"` before baseline eval.
  - `eval/run_eval.py`: CLI runner (`--mode baseline|hybrid|rerank|full_parse|holdout`, `--local` fallback) that maps each mode to its frozen prefix (`exp_base_`, `exp_hyb_`, `exp_parse_`), refuses `UNVERIFIED` items, calls `api/retrieval.py`, runs `retrieval_recall_py`, `numeric_match_py`, 1-call LLM-judge, tracks latency/RSS, and appends to `docs/RESULTS.md`.
- **`scripts/cleanup_local.py` (`D-007`, `D-008`):** Defaults to `--dry-run` (lists files, `exp_*` collections, and MB to free); `--apply` deletes only after user OK. Never deletes non-`exp_` collections unless explicitly pruning legacy unprefixed collections post-`v2_` verification.

### 2. Data Model
- **Qdrant Collection (`<COLLECTION_PREFIX><safe_name>`):**
  - Legacy prod & `exp_base_*` collections: unnamed dense vector (`384`-d, `BAAI/bge-small-en-v1.5`, Cosine).
  - Hybrid `exp_hyb_*`, `exp_parse_*`, and `v2_*` prod collections (`D-005`, `D-008`): named dense vector + named sparse vector (`Qdrant/bm25`, `Modifier.IDF`); payload preserves `page`, `type` (`"table"` | `"text"`), `important`, `source`, `source_file`.
- **Extraction Profile JSON (`ipo_profiles` & `ipo_analysis_cache/`):** Adds `meta.financial_chunks_found` (int), `meta.tables_found` (int), `meta.llm_error` (str | null) (`D-003`).
- **Golden Set (`eval/golden_set.json`):** Array of `{id, ipo_name, symbol, collection, split ("tuning"|"holdout"), type ("numeric"|"qualitative"|"unanswerable"), question, expected_answer, page_ref ([int, ...], 1-based PDF pages), status ("UNVERIFIED"|"VERIFIED")}` (`D-004`).
- **Results Log (`docs/RESULTS.md`):** Markdown table `| Slice / Run | Config Flags | Metric | Before | After | p50/p95 Latency | Peak RSS (MB) |` (`D-004`).

### 3. APIs & Config Flags
- **HTTP API (`api/function_app.py`):** Existing `POST /api/chat` and `GET /api/ipos/{ipo_name}` contracts unchanged; `/diag` and `/bench` removed (`D-005`).
- **Config Flags (env vars, default to current baseline behavior until promoted):**
  - `RETRIEVAL_MODE=dense|hybrid` (default `dense` during experiments) (`D-005`)
  - `ENABLE_RERANKER=false|true` (default `false` during experiments) (`D-005`)
  - `DROP_TOC_FILTER=false|true` (default `false` during experiments) (`D-006`)
  - `COLLECTION_PREFIX=""` (set `"exp_base_"` / `"exp_hyb_"` / `"exp_parse_"` for eval, `"v2_"` for prod cutover) (`D-008`)
  - `EXP_MODE=false|true` (when `true`, requires `COLLECTION_PREFIX.startswith("exp_")`) (`D-008`)

### 4. Key Flows (3-Stage Flow, `D-008`)
1. **Stage 1 (Bug-Fix & Verified Golden Set):** Fix `rhp_agent` → ingest 5 IPOs into `exp_base_*` → draft & user-verify `eval/golden_set.json` → extract `api/retrieval.py` → run RAG baseline (`exp_base_*`) → fix `ipo_extractor.py` & run extraction baseline.
2. **Stage 2 (Measure 3 Levers on `exp_*`):**
   - `+hybrid` (`exp_hyb_*`, `RETRIEVAL_MODE=hybrid`) → check keep/drop (`>= +10 pp`, `<= +500 ms`).
   - `+reranker` (`exp_hyb_*`, `ENABLE_RERANKER=true`) → check keep/drop (`>= +5 pp`, `< 1,500 MB` RSS, `<= +1,000 ms`).
   - `+full_parse` (`exp_parse_*`, `DROP_TOC_FILTER=true`) → check keep/drop (`>= -2 pp`, `< 85%` table recall triggers Docling).
   - `holdout` single-pass eval with winning config.
3. **Stage 3 (Blue-Green `v2_` Prod Rebuild, Deploy & Cleanup):**
   - Re-acquire clean RHPs & re-index all ~16 prod IPOs into `v2_<safe_name>` (legacy collections untouched).
   - Re-extract any broken `ipo_profiles`.
   - Deploy `api/` via `deploy-backend.yml` (initially `COLLECTION_PREFIX=""`), smoke-test `v2_*`, then promote Azure App Settings (`COLLECTION_PREFIX="v2_"` + winning flags) & `nightly_precache.yml`.
   - **Rollback:** Flip Azure App Settings back (`COLLECTION_PREFIX=""`, `RETRIEVAL_MODE=dense`, `ENABLE_RERANKER=false`) in seconds.
   - Run `scripts/cleanup_local.py --dry-run`, then `--apply` with user OK.

### 5. Failure Handling & Security
- **Extraction (`D-003`):** 30s timeout + bounded retries; any mandatory section failure aborts cache/Supabase write and logs `meta.llm_error`.
- **Eval Fallback (`D-004`):** If `LANGSMITH_API_KEY` is missing or LangSmith quota (5,000 traces/mo) is hit, `--local` / automatic fallback writes results locally without failing.
- **Prod Protection (`D-008`):** `EXP_MODE=true` blocks non-`exp_` Qdrant writes/deletes; cleanup defaults to `--dry-run`.
- **Security:** All API keys (`GEMINI_API_KEY`, `QDRANT_API_KEY`, `SUPABASE_KEY`, `LANGSMITH_API_KEY`) stay in gitignored `.env` / Azure App Settings; unanswerable/trap eval items verify the chatbot does not hallucinate.

### 6. Deployment Outline
- Local / GitHub Actions (`nightly_precache.py`): runs ingestion & `v2_` re-indexing; Azure Functions Linux Consumption (`deploy-backend.yml`) serves `api/function_app.py` + `api/retrieval.py` with singletons (< 1,500 MB RSS vs 2,432 MB cgroup limit, `D-005`). No new cloud services or queues added.

---

## Current state (as-built)

### 1. Parsing (PDF to text & tables)
- **PDF acquisition:** `find_and_download_all_pdfs()` in [rhp_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/rhp_agent.py) downloads RHP/DRHP PDFs (skipping files smaller than `MIN_REAL_DOC_BYTES`).
- **Entry point:** `process_and_store_document()` in [chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L195-L199) calls `process_pdf_with_pdfplumber(pdf_path, max_pages=900)` in [document_processor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L157-L319).
- **TOC-based page selection:** `_detect_toc_sections()` scans the first `min(30, total_pages)` pages using PyMuPDF (`fitz`) for dot-leader TOC lines matching 13 keywords in `TARGET_SECTIONS` ([document_processor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L42-L56), [L94-L120](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L94-L120)). If 3 or more sections are found, `_get_pages_to_process()` selects `[start - 5, next_start + 20)` per section; otherwise it falls back to all pages, capped by `max_pages=900` ([document_processor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L123-L138), [L186-L188](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L186-L188)).
- **Pass 1 (PyMuPDF):** Extracts text via `get_text("text")` on selected pages, skips pages whose first 600 characters match `SKIP_PAGE_HINTS`, flags `important` using `IMPORTANT_SECTION_HINTS` (first 400 chars), and flags `has_table` via `_page_likely_has_table()` (>= 3 lines with >= 3 numeric tokens or >= 4 double-spaces) ([document_processor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L60-L67), [L141-L152](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L141-L152), [L214-L234](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L214-L234)).
- **Pass 2 (pdfplumber):** Opens the PDF with `pdfplumber.open()` and runs `extract_tables()` **only** on Pass 1 `table_pages`. Each table is converted to markdown (`_table_to_markdown()`), discarded if `< 20` stripped characters, truncated to `TABLE_MAX_ROWS_INLINE = 60` rows (+2 header/separator lines) by `_truncate_table_markdown()`, and prefixed with `[TABLE — page N]` ([document_processor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L70-L89), [L251-L283](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L251-L283)).
- **Legacy parser:** `analyze_rhp()` in [rhp_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/rhp_agent.py#L663-L731) uses `PyPDFLoader` (`chunk_size=5000, chunk_overlap=300`); it is imported in [scripts/nightly_precache.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/scripts/nightly_precache.py#L29) but not called in the main pipeline.

### 2. Chunking (method, sizes, metadata)
- **Method:** Narrative text (pages with `len(narrative) > 80` after collapsing 3+ newlines) is split with `RecursiveCharacterTextSplitter` ([document_processor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L246-L249), [L294-L306](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L294-L306)). Extracted tables are stored as one `Document` chunk per table without further splitting ([document_processor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L269-L278)).
- **Sizes:** `NARRATIVE_CHUNK_SIZE = 1000` characters, `NARRATIVE_CHUNK_OVERLAP = 120` characters; table chunks are bounded only by `TABLE_MAX_ROWS_INLINE = 60` rows ([document_processor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L21-L23)).
- **Metadata:** `page` (1-indexed int), `type` (`"table"` or `"text"`), `important` (bool), `source` (PDF basename) set in [document_processor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L272-L277), and `source_file` (PDF basename) added in [chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L203-L204).
- **Local chunk cache:** `all_docs` is pickled to `parsed_chunks_cache/<safe_name>.pkl` and reused if present when the vectorstore is not yet cached ([chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L149-L165), [L215-L221](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L215-L221)).

### 3. Embeddings (model, dimensions)
- **Model:** `FastEmbedEmbeddings(model_name="BAAI/bge-small-en-v1.5")` ([chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L144), [L232](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L232); [api/function_app.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/api/function_app.py#L126); [scripts/reextract_active_ipos.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/scripts/reextract_active_ipos.py#L39)). Note: `EMBEDDING_MODEL = "all-MiniLM-L6-v2"` is defined at [chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L50) but unused.
- **Dimensions:** `UNKNOWN` (not specified in the codebase; uses FastEmbed's default for `BAAI/bge-small-en-v1.5`).

### 4. Index / Vector DB (what, where it lives, how it is updated)
- **Backends:**
  - **Qdrant Cloud** (`QdrantVectorStore` / `QdrantClient` at `QDRANT_URL`) when `USE_QDRANT=true` and `QDRANT_URL` is set ([chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L59-L93); [api/function_app.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/api/function_app.py#L127-L132)).
  - **ChromaDB** (local fallback/dev default) persisted at `ipo_vectorstores/<collection_name>` ([chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L51), [L100-L104](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L100-L104)).
- **Collection naming & registry:** `_safe_name(ipo_name)` strips non-alphanumeric characters except space, `-`, and `_` ([chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L65-L66); [api/function_app.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/api/function_app.py#L99-L100)). Qdrant collections are tracked in Supabase table `ipo_cache_registry` ([supabase_client.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/supabase_client.py#L114-L142); [scripts/supabase_schema.sql](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/scripts/supabase_schema.sql#L8-L20)).
- **Updates & eviction:**
  - `process_and_store_document()` checks `_ipo_is_cached()` (`points_count > 0` in Qdrant or local directory exists); if uncached, it uploads chunks in batches of `batch_size = 25` with up to 3 retries (`2s` sleep) and `0.5s` between batches ([chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L107-L120), [L233-L257](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L233-L257)).
  - GitHub Actions workflow [.github/workflows/nightly_precache.yml](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/.github/workflows/nightly_precache.yml) runs [scripts/nightly_precache.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/scripts/nightly_precache.py) daily at `30 20 * * *` UTC (2:00 AM IST) with `USE_QDRANT=true` and `STRICT_QDRANT=true` to ingest new `Current`/`Upcoming` IPOs and evict unprotected `Past` IPOs beyond `limit=10`.

### 5. Structured parameter extraction (prompts, models, retries, validation)
- **Scope:** `extract_ipo_profile()` in [ipo_extractor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L451-L577) runs 5 RHP-based LLM extraction steps plus `analyze_sentiment()` to build a JSON profile (`meta`, `basic_info`, `business_overview`, `financial_summary`, `peer_comparison`, `objects_of_issue`, `management`, `company_overview`, `risk_factors`, `strengths`, `sentiment`).
- **Prompts & retrieval:**
  1. `OFFER_BASIC_PROMPT` (`_extract_offer_and_basic`): 3 vectorstore queries (`k_per_query=6`) + Tavily web search (`max_results=2`) ([ipo_extractor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L111-L144), [L293-L321](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L293-L321)).
  2. `FINANCIALS_METRICS_PROMPT` (`_extract_financials_and_metrics`): 3 vectorstore queries (`k_per_query=6`) ([ipo_extractor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L146-L199), [L324-L343](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L324-L343)).
  3. `BUSINESS_OVERVIEW_PROMPT` (`_extract_business_overview`): 2 vectorstore queries (`k_per_query=5`) ([ipo_extractor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L201-L227), [L346-L364](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L346-L364)).
  4. `MANAGEMENT_PROMOTERS_PROMPT` (`_extract_management_and_promoters`): 2 vectorstore queries (`k_per_query=5`) ([ipo_extractor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L229-L252), [L367-L385](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L367-L385)).
  5. `RISK_FACTORS_PROMPT` and `STRENGTHS_PROMPT` (inline in `extract_ipo_profile`): 1 vectorstore query each (`k_per_query=6`) ([ipo_extractor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L254-L288), [L501-L525](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L501-L525)).
  - `_get_context_for_queries()` runs `_current_vs.similarity_search(q, k=k_per_query)`, sorts table chunks first, and deduplicates by exact text ([ipo_extractor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L59-L78)).
- **Models:** `get_llm(purpose="extraction", temperature=0)` routes to Mistral `mistral-small-latest` (with Gemini `gemini-3.1-flash-lite` attached via `.with_fallbacks()`) → Gemini `gemini-3.1-flash-lite` → Groq `openai/gpt-oss-120b` → OpenRouter `meta-llama/llama-3.3-70b-instruct` ([ipo_extractor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L479); [agents/tools.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/agents/tools.py#L201-L211), [L320-L414](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/agents/tools.py#L320-L414)).
- **Retries & validation:** No per-pipeline retry loop; exceptions return `{}` or `[]`, with `time.sleep(1.0)` between steps ([ipo_extractor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L484-L524)). `_parse_json()` strips markdown fences and regex-extracts JSON ([ipo_extractor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L81-L106)). No schema/Pydantic validation is applied to extracted RHP fields; missing sections fall back to empty defaults ([ipo_extractor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L538-L566)). Profiles are cached in `ipo_analysis_cache/<safe>_profile.json` and Supabase `ipo_profiles` ([ipo_extractor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/ipo_extractor.py#L468-L477); [supabase_client.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/supabase_client.py#L76-L92)).

### 6. Chatbot retrieval (top-k, filters, reranking, prompt, model)
There are two separate RAG chain implementations:
- **Production Azure Function (`POST /api/chat`)** in [api/function_app.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/api/function_app.py#L102-L204):
  - **Top-k & retrieval:** Dense MMR on `QdrantVectorStore` (`search_type="mmr"`, `k=8`, `fetch_k=24`, `lambda_mult=0.6`) ([api/function_app.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/api/function_app.py#L134-L137)).
  - **Filters / Reranking:** None (only MMR diversity).
  - **Prompt:** `contextualize_q_prompt` (history-aware rewrite) + `qa_system_prompt` (RHP-only grounding, `[TABLE — page N]` handling, page citations, compact <= 3-4 column tables) ([api/function_app.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/api/function_app.py#L139-L166)).
  - **Model:** `ChatGroq(model_name="openai/gpt-oss-120b", temperature=0)` if `GROQ_API_KEY` is set; otherwise `ChatGoogleGenerativeAI(model="gemini-2.0-flash", temperature=0)` ([api/function_app.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/api/function_app.py#L114-L123)).
- **Streamlit / local chain (`create_rag_chain`)** in [chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L273-L371):
  - **Top-k & retrieval:** `EnsembleRetriever` combining `BM25Retriever` (`SPARSE_K = 10`, weight `0.4`) and dense MMR (`DENSE_K = 10`, `fetch_k = 30`, `lambda_mult = 0.6`, weight `0.6`). `FINAL_K = 8` is defined at [chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L56) but unused. Because `BM25Retriever` calls `vectorstore.get(...)`, which `QdrantVectorStore` does not implement, Qdrant mode catches the exception and falls back to dense-only MMR ([chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L299-L321)).
  - **Filters / Reranking:** None (only `EnsembleRetriever` score fusion when BM25 succeeds, plus MMR).
  - **Prompt:** Same `contextualize_q_prompt` and `qa_system_prompt` ([chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L327-L366)).
  - **Model:** `get_llm(purpose="chat", temperature=0.1)` (`gemini-3.1-flash-lite` primary → `mistral-small-latest` → `openai/gpt-oss-120b` / OpenRouter), with `try/except RuntimeError` fallback to `ChatGroq(model_name="openai/gpt-oss-120b", temperature=0)` ([chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L283-L289); [agents/tools.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/agents/tools.py#L337-L355)).

### 7. Temporary patches and workarounds in the code
- `process_pdf_with_unstructured` kept as a forwarding alias to `process_pdf_with_pdfplumber` ([document_processor.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/document_processor.py#L323-L328)).
- Local pickle cache `parsed_chunks_cache/<safe_name>.pkl` to skip re-downloading/re-parsing ([chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L149-L165)).
- Embedding batch size set to `25` (despite comments citing `256`) with 3 retries and `0.5s` sleep per batch ([chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L233-L257)).
- Silent fallback from Qdrant to local ChromaDB unless `STRICT_QDRANT=true` ([chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L94-L98)).
- `try/except` fallbacks around `get_llm()` and `vectorstore.get()` for BM25 ([chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L283-L289), [L299-L321](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L299-L321)).
- Hardcoded `FASTEMBED_CACHE_PATH = "/tmp/fastembed_cache"` at import time in Azure Functions ([api/function_app.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/api/function_app.py#L5)).
- Read-time sanitization of `peer_comparison` (`"NA"` / malformed items) and live-patching of `basic_info` from `fetch_nse_ipo_detail()` on `GET /api/ipos/{ipo_name}` ([api/function_app.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/api/function_app.py#L50-L91)).
- Eviction deletes 4 candidate collection name formats (`col`, `_safe_name(name)`, `name.replace(" ", "_")`, `name`) ([scripts/nightly_precache.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/scripts/nightly_precache.py#L227-L238)).
- Manual `ACTIVE_IPOS` re-extraction script against existing vectorstores ([scripts/reextract_active_ipos.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/scripts/reextract_active_ipos.py)).

### 8. Config and environment variables (names only)
- **LLM providers:** `GEMINI_API_KEY` ([agents/tools.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/agents/tools.py#L296)), `GOOGLE_API_KEY` ([api/function_app.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/api/function_app.py#L120)), `GROQ_API_KEY` ([agents/tools.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/agents/tools.py#L297)), `MISTRAL_API_KEY` ([agents/tools.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/agents/tools.py#L298)), `OPENROUTER_API_KEY` ([agents/tools.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/agents/tools.py#L405)).
- **Vector DB:** `USE_QDRANT`, `QDRANT_URL`, `QDRANT_API_KEY`, `STRICT_QDRANT` ([chatbot_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L59-L61), [L95](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/chatbot_agent.py#L95)).
- **Database:** `SUPABASE_URL`, `SUPABASE_KEY` ([supabase_client.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/supabase_client.py#L40-L41)).
- **Sentiment / web search:** `TAVILY_API_KEY`, `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USER_AGENT` ([sentiment_agent.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/sentiment_agent.py#L52-L62)).
- **Runtime / CI:** `FASTEMBED_CACHE_PATH` ([api/function_app.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/api/function_app.py#L5)), `ANONYMIZED_TELEMETRY` ([scripts/reextract_active_ipos.py](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/scripts/reextract_active_ipos.py#L20)), `AZURE_FUNCTIONAPP_NAME`, `AZURE_FUNCTIONAPP_PACKAGE_PATH`, `PYTHON_VERSION`, `AZURE_FUNCTIONAPP_PUBLISH_PROFILE` ([.github/workflows/deploy-backend.yml](file:///c:/Users/MANISH/Desktop/IPO%20project%20200/.github/workflows/deploy-backend.yml#L13-L35)).
