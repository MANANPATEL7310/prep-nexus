# PrepNexus · File map

Start with phase 1. Every path is relative to PrepNexus. The ZIP contains the files in this map. A phase indicates when to implement a file. The scaffold includes placeholders, so a file existing does not mean the feature works.

## Start with a single embedding

1. Read modal_services/README.md and docs/API_CONTRACTS.md.
2. Confirm modal_services/check_embedding.py checks **512-dim** output and run python3 modal_services/check_embedding.py from the project root with synthetic data.
3. Implement volumes.py and images.py, then downloads/download_embedding.py, inference/embedding_api.py and deploy.py under modal_services for `Qwen/Qwen3-Embedding-0.6B` (512-dim).
4. After deployment, save one actual response as response.json locally. Run python3 modal_services/check_embedding.py response.json and record the result in docs/DEVELOPMENT_PROGRESS.md. This checks shape and numeric values only.
5. Next, implement `downloads/download_text.py` and `inference/text_api.py` for the unified multimodal `Qwen/Qwen3.5-9B` model (L4 GPU, FP8/INT8, horizontal autoscaling).

## Where to make changes

| Change | Starting point |
|---|---|
| A slide loses a diagram | backend/app/document_intelligence/visuals.py |
| Correct image appears under the wrong paragraph | backend/app/document_intelligence/relationships.py |
| A unit is missing from the guide | knowledge/coverage_analysis.py and generation/content_planner.py under backend/app |
| Wrong model response format | Compare modal_services/inference/ with backend/app/providers/modal/ and docs/API_CONTRACTS.md |
| Upload succeeds but progress freezes | backend/scripts/worker.py and backend/app/services/job_service.py |
| A diagram is unnecessary | backend/app/generation/visual_planner.py |
| Diagram prints across two pages | backend/app/rendering/templates/print.css |

## Development roadmap

- [ ] **Phase 0** — Review scope and contracts.
- [x] **Phase 1** — Verify the two Modal model endpoints (`Qwen3-Embedding-0.6B` 512-dim CPU, then `Qwen3.5-9B` multimodal GPU with horizontal scaling).
- [x] **Phase 2** — Produce Document IR from local samples.
- [x] **Phase 3** — Verify user and workspace isolation.
- [x] **Phase 4** — Upload private files with quota checks.
- [x] **Phase 5** — Test backend provider clients.
- [x] **Phase 6** — Resume interrupted ingestion jobs.
- [x] **Phase 7** — Find cited chunks from multiple files.
- [x] **Phase 8** — Check unit and topic coverage.
- [x] **Phase 9** — Rank questions with and without past papers.
- [x] **Phase 10** — Generate a complete guide in both modes.
- [x] **Phase 11** — Inspect PDF and DOCX exports.
- [x] **Phase 12** — Test cited follow-up answers.
- [ ] **Phase 13** — Connect React screens to FastAPI.
- [ ] **Phase 14** — Run end-to-end checks before deployment.

Optional files can wait until a concrete use case arises.

## Folder index

### Repository root

| File | Phase | Responsibility |
|---|---|---|
| `README.md` | 0 | Start here for scope, first task and deployment boundaries. |
| `AGENTS.md` | 0 | Give coding agents the project conventions and current scope. |
| `.gitignore` | 0 | Exclude credentials, environments, local data and build outputs. |

### docs/

| File | Phase | Responsibility |
|---|---|---|
| `PROJECT_CONTEXT.md` | 0 | Define the student problem, inputs and three outputs. |
| `ARCHITECTURE.md` | 0 | Explain how the UI, backend, hosted models and storage interact. |
| `DATABASE.md` | 3 | Plan ownership, tables, keys and relationships. |
| `DOCUMENT_IR.md` | 2 | Define the shared representation of pages, text, images and links. |
| `API_CONTRACTS.md` | 1 | Record request and response examples before integrating services. |
| `DEVELOPMENT_ROADMAP.md` | 0 | List the agreed phases and their completion checks. |
| `DEVELOPMENT_PROGRESS.md` | 0 | Record the last verified step and the next task. |
| `FILE_MAP.md` | 0 | Find a file by folder, purpose or development phase. |

### modal_services/

| File | Phase | Responsibility |
|---|---|---|
| `check_embedding.py` | 1 | Check one response locally with synthetic or saved JSON. |
| `README.md` | 1 | Follow the embedding test checklist first. |
| `requirements.txt` | 1 | List local dependencies for working with Modal. |
| `images.py` | 1 | Define container dependencies for CPU and GPU inference. |
| `volumes.py` | 1 | Define the shared model cache and mount path. |
| `deploy.py` | 1 | Register only the inference apps that are ready for deployment. |

### modal_services/downloads/

| File | Phase | Responsibility |
|---|---|---|
| `download_embedding.py` | 1 | Cache `Qwen/Qwen3-Embedding-0.6B` by revision. |
| `download_text.py` | 1 | Cache unified multimodal `Qwen/Qwen3.5-9B` by revision when embedding tests pass. |
| `download_vision.py` | opt | Deferred/optional; unused while `Qwen/Qwen3.5-9B` handles both text and vision. |

### modal_services/inference/

| File | Phase | Responsibility |
|---|---|---|
| `embedding_api.py` | 1 | Serve authenticated batches of texts as **512-value** L2-normalized vectors (`Qwen/Qwen3-Embedding-0.6B`, CPU). |
| `text_api.py` | 1 | Serve unified multimodal `Qwen/Qwen3.5-9B` (text + vision/diagram requests, L4 GPU, FP8/INT8, horizontal autoscaling). |
| `vision_api.py` | opt | Deferred/optional; only deploy separately if isolation requires a second `Qwen3.5-9B` replica pool or a benchmarked specialist model. |

### backend/

| File | Phase | Responsibility |
|---|---|---|
| `requirements.txt` | 2 | Track Python dependencies for the backend and parsers. |
| `alembic.ini` | 3 | Configure migration paths and obtain the database URL from the environment. |
| `.env.example` | 3 | List backend settings without actual credentials. |

### backend/app/

| File | Phase | Responsibility |
|---|---|---|
| `main.py` | 3 | Create FastAPI and register the API routes. |

### backend/app/api/v1/

| File | Phase | Responsibility |
|---|---|---|
| `router.py` | 3 | Combine endpoints under /api/v1. |
| `auth.py` | 3 | Return the current verified student profile. |
| `workspaces.py` | 3 | Create and list subject workspaces. |
| `documents.py` | 4 | Start and confirm uploads, group paper photos and delete files. |
| `jobs.py` | 6 | Return job stage, progress and recoverable errors. |
| `topics.py` | 8 | List organized units, topics and source references. |
| `questions.py` | 9 | Return ranked important questions and reasons. |
| `generation.py` | 10 | Accept study guide requests and return a job ID. |
| `exports.py` | 11 | Return authorized download links for completed files. |
| `chat.py` | 12 | Receive follow-up questions and return cited answers. |

### backend/app/core/

| File | Phase | Responsibility |
|---|---|---|
| `config.py` | 3 | Load and validate environment variables. |
| `security.py` | 3 | Verify Supabase tokens and check workspace access. |
| `logging.py` | 3 | Log job IDs and stages without student content or secrets. |
| `exceptions.py` | 3 | Map application errors to consistent HTTP responses. |

### backend/app/database/

| File | Phase | Responsibility |
|---|---|---|
| `base.py` | 3 | Register SQLAlchemy metadata for migrations. |
| `session.py` | 3 | Manage the PostgreSQL connection pool and transactions. |

### backend/app/models/

| File | Phase | Responsibility |
|---|---|---|
| `workspace.py` | 3 | Define subject ownership and settings. |
| `document.py` | 4 | Track file keys, document roles, exam year and photo order. |
| `usage.py` | 4 | Record storage reservations and model usage. |
| `element.py` | 6 | Store extracted elements, positions, assets and links. |
| `job.py` | 6 | Track job state, steps, attempts and checkpoints. |
| `chunk.py` | 7 | Associate text chunks and vectors with source elements. |
| `topic.py` | 8 | Store canonical topics, aliases and source links. |
| `question.py` | 9 | Store paper questions, topic links and ranking evidence. |
| `generation.py` | 10 | Save guide versions, sections, citations and output keys. |
| `conversation.py` | 12 | Store chat threads and messages. |

### backend/app/schemas/

| File | Phase | Responsibility |
|---|---|---|
| `document_ir.py` | 2 | Validate normalized pages, elements and relationships. |
| `workspace.py` | 3 | Define workspace creation and response fields. |
| `document.py` | 4 | Validate uploads and ordered exam pages. |
| `inference.py` | 5 | Validate model inputs and responses. |
| `job.py` | 6 | Define progress and error responses. |
| `topic.py` | 8 | Describe the unit and topic hierarchy. |
| `question.py` | 9 | Separate historical questions from generated practice questions. |
| `generation.py` | 10 | Define options, section structure and visual plans. |
| `chat.py` | 12 | Validate messages and citations. |

### backend/app/repositories/

| File | Phase | Responsibility |
|---|---|---|
| `workspace_repository.py` | 3 | Query workspaces belonging to a student. |
| `document_repository.py` | 4 | Save files and later their extracted element links. |
| `usage_repository.py` | 4 | Reserve and reconcile usage in transactions. |
| `job_repository.py` | 6 | Claim pending jobs and save checkpoints. |
| `vector_repository.py` | 7 | Store embeddings and query within a workspace. |
| `topic_repository.py` | 8 | Save topics and their source mappings. |
| `question_repository.py` | 9 | Fetch past questions and persist rankings. |
| `generation_repository.py` | 10 | Save guide sections and export records. |
| `conversation_repository.py` | 12 | Read and append messages for an authorized thread. |

### backend/app/services/

| File | Phase | Responsibility |
|---|---|---|
| `workspace_service.py` | 3 | Apply membership and workspace rules. |
| `document_service.py` | 4 | Coordinate upload confirmation and document registration. |
| `storage_service.py` | 4 | Choose private object keys and manage file lifecycles. |
| `usage_service.py` | 4 | Check quotas before writes or model calls. |
| `job_service.py` | 6 | Start, update and resume processing jobs. |
| `generation_service.py` | 10 | Validate guide requests and schedule generation jobs. |

### backend/app/providers/

| File | Phase | Responsibility |
|---|---|---|
| `ai_gateway.py` | 5 | Choose a configured model client by task and budget. |

### backend/app/providers/modal/

| File | Phase | Responsibility |
|---|---|---|
| `embedding_client.py` | 5 | Send text batches to the deployed `Qwen3-Embedding-0.6B` (512-dim) API. |
| `text_client.py` | 5 | Send text prompts to the deployed `Qwen3.5-9B` multimodal API. |
| `vision_client.py` | 5 | Send selected images to the same `Qwen3.5-9B` multimodal API (configurable URL if ever split later). |

### backend/app/providers/groq/

| File | Phase | Responsibility |
|---|---|---|
| `client.py` | opt | Optional client for limited lightweight requests. |

### backend/app/providers/gemini/

| File | Phase | Responsibility |
|---|---|---|
| `client.py` | 12 | Optional Gemini Flash OpenAI-compatible fallback client (`Groq -> Gemini -> Modal`). |

### backend/app/providers/nvidia/

| File | Phase | Responsibility |
|---|---|---|
| `client.py` | opt | Optional client for approved specialist tasks. |

### backend/app/providers/storage/

| File | Phase | Responsibility |
|---|---|---|
| `r2_client.py` | 4 | Perform private R2 reads, writes, deletes and signed URL operations. |

### backend/app/document_intelligence/

| File | Phase | Responsibility |
|---|---|---|
| `pipeline.py` | 2 | Convert one input into validated Document IR without database writes. |
| `text_parser.py` | 2 | Read TXT and Markdown while preserving headings and order. |
| `pdf_parser.py` | 2 | Extract PDF text, positions and embedded images. |
| `slides_parser.py` | 2 | Read PPTX objects and preserve slide numbers. |
| `office_converter.py` | 2 | Convert legacy PPT and render slides with grouped shapes. |
| `docx_parser.py` | 2 | Extract Word headings, paragraphs, tables and figures. |
| `image_preprocessor.py` | 2 | Use OpenCV to deskew, crop and correct photographed pages. |
| `ocr.py` | 2 | Read text from scans and report uncertain regions. |
| `visuals.py` | 2 | Extract figures or crop rendered pages for compound diagrams. |
| `normalize.py` | 2 | Map each parser output to common ordered elements. |
| `relationships.py` | 2 | Connect captions, paragraphs, figures and continued content. |
| `validation.py` | 2 | Check IDs, page order, missing references and unreadable pages. |
| `vision_analysis.py` | 6 | Enrich selected figures through the vision client and reuse results. |

### backend/app/knowledge/

| File | Phase | Responsibility |
|---|---|---|
| `topic_extraction.py` | 8 | Collect candidate concepts from headings and content. |
| `topic_normalization.py` | 8 | Merge equivalent names while keeping distinct subtopics. |
| `topic_mapping.py` | 8 | Link topics to source elements and optional syllabus units. |
| `coverage_analysis.py` | 8 | Flag missing units or topics with insufficient material. |

### backend/app/retrieval/

| File | Phase | Responsibility |
|---|---|---|
| `chunking.py` | 7 | Split text by section while retaining page and figure IDs. |
| `indexing.py` | 7 | Batch embeddings and write searchable chunks. |
| `hybrid_search.py` | 7 | Combine keyword and semantic matches within one workspace. |
| `context_builder.py` | 7 | Gather evidence, neighboring text, figures and citations. |

### backend/app/exam_analysis/

| File | Phase | Responsibility |
|---|---|---|
| `paper_parser.py` | 9 | Group exam pages and split questions and subparts. |
| `question_mapping.py` | 9 | Match question variants to topics. |
| `priority_scoring.py` | 9 | Rank by distinct papers, recency and course coverage. |
| `important_questions.py` | 9 | Present evidence and clearly labeled new practice questions. |

### backend/app/generation/

| File | Phase | Responsibility |
|---|---|---|
| `content_planner.py` | 10 | Plan a section for every selected topic. |
| `concept_generator.py` | 10 | Write concept explanations from source evidence. |
| `qa_generator.py` | 10 | Write exam-style questions with detailed answers. |
| `visual_planner.py` | 10 | Choose original figures, generated diagrams, tables or text alone. |
| `content_validator.py` | 10 | Check citations, coverage and visual references. |

### backend/app/rendering/

| File | Phase | Responsibility |
|---|---|---|
| `document_assembler.py` | 11 | Combine sections, figures and references in order. |
| `pdf_renderer.py` | 11 | Render the guide or question list to PDF. |
| `docx_renderer.py` | 11 | Build an editable Word document. |

### backend/app/rendering/diagrams/

| File | Phase | Responsibility |
|---|---|---|
| `mermaid_renderer.py` | 11 | Render validated flowcharts and sequence diagrams. |
| `graphviz_renderer.py` | opt | Draw graph and tree layouts if needed. |
| `plot_renderer.py` | opt | Plot supported functions with Matplotlib. |

### backend/app/rendering/templates/

| File | Phase | Responsibility |
|---|---|---|
| `guide.html` | 11 | Structure the print layout for the exported PDF. |
| `print.css` | 11 | Control margins, page breaks and figure sizes. |

### backend/app/chatbot/

| File | Phase | Responsibility |
|---|---|---|
| `chat_service.py` | 12 | Coordinate thread history, retrieval and answering. |
| `query_rewriting.py` | 12 | Resolve references such as explain the second step. |
| `response_generator.py` | 12 | Answer from evidence and cite original slides or pages. |

### backend/app/prompts/

| File | Phase | Responsibility |
|---|---|---|
| `vision.md` | 6 | Ask for diagram labels, arrows and uncertain details. |
| `topics.md` | 8 | Identify equivalent topics and preserve subtopics. |
| `questions.md` | 9 | Write practice questions grounded in source material. |
| `concepts.md` | 10 | Specify the structure of a concept explanation. |
| `qa.md` | 10 | Specify the question and model answer format. |
| `visuals.md` | 10 | Choose a visual using available figure IDs. |
| `chat.md` | 12 | Require grounded answers and source references. |

### backend/app/pipelines/

| File | Phase | Responsibility |
|---|---|---|
| `ingestion_pipeline.py` | 6 | Coordinate R2 fetch, parsing, optional vision and persistence. |
| `knowledge_pipeline.py` | 8 | Run indexing and topic organization across documents. |
| `exam_pipeline.py` | 9 | Analyze optional past papers and rank questions. |
| `generation_pipeline.py` | 10 | Plan, generate, validate and later export the guide. |

### backend/app/utils/

| File | Phase | Responsibility |
|---|---|---|
| `file_types.py` | 2 | Check file types and choose a parser. |
| `hashing.py` | 4 | Compute content checksums to detect repeated uploads. |

### backend/migrations/

| File | Phase | Responsibility |
|---|---|---|
| `env.py` | 3 | Connect Alembic to application metadata. |
| `script.py.mako` | 3 | Provide the Alembic revision template. |

### backend/migrations/versions/

| File | Phase | Responsibility |
|---|---|---|
| `README.md` | 3 | Keep generated, reviewed migration revisions here. |

### backend/scripts/

| File | Phase | Responsibility |
|---|---|---|
| `inspect_document.py` | 2 | Parse a sample locally and export JSON for inspection. |
| `check_models.py` | 5 | Test authorized model calls and record latency. |
| `worker.py` | 6 | Claim queued jobs and dispatch the appropriate Python pipeline. |

### backend/tests/

| File | Phase | Responsibility |
|---|---|---|
| `test_document_ir.py` | 2 | Check ordering, duplicate IDs and dangling figure links. |
| `test_parsers.py` | 2 | Test digital files, slides and photographed papers. |
| `test_access.py` | 3 | Check cross-workspace access is denied. |
| `test_storage.py` | 4 | Test quota reservations and failed uploads using fake storage. |
| `test_providers.py` | 5 | Simulate bad model responses and timeouts. |
| `test_ingestion.py` | 6 | Check retries avoid duplicating records. |
| `test_retrieval.py` | 7 | Check relevant results and source references. |
| `test_topics.py` | 8 | Check aliases, distinct subtopics and missing units. |
| `test_questions.py` | 9 | Check duplicate papers and missing past papers. |
| `test_generation.py` | 10 | Check topic coverage and both formats. |
| `test_rendering.py` | 11 | Verify readable exports with figures and tables. |
| `test_chat.py` | 12 | Test follow-up references and missing evidence. |
| `test_end_to_end.py` | 14 | Exercise a complete subject using controlled test data. |

### frontend/

| File | Phase | Responsibility |
|---|---|---|
| `index.html` | 13 | Provide the Vite browser entry point. |
| `package.json` | 13 | Define client dependencies and development commands. |
| `vite.config.ts` | 13 | Configure React and Vite. |
| `tsconfig.json` | 13 | Configure TypeScript checks. |
| `.env.example` | 13 | List public API and Supabase browser settings. |

### frontend/public/

| File | Phase | Responsibility |
|---|---|---|
| `favicon.svg` | 13 | Provide the browser tab icon. |

### frontend/src/

| File | Phase | Responsibility |
|---|---|---|
| `main.tsx` | 13 | Mount React into the browser page. |
| `App.tsx` | 13 | Compose routes and session handling. |

### frontend/src/assets/

| File | Phase | Responsibility |
|---|---|---|
| `theme.css` | 13 | Define typography, colors and spacing. |

### frontend/src/components/

| File | Phase | Responsibility |
|---|---|---|
| `AppLayout.tsx` | 13 | Share navigation across screens. |
| `ProgressBar.tsx` | 13 | Show current job stage and completion. |
| `SourceLink.tsx` | 13 | Open an authorized source page or slide. |

### frontend/src/features/

| File | Phase | Responsibility |
|---|---|---|
| `UploadPanel.tsx` | 13 | Select reading material and order paper photos. |
| `TopicList.tsx` | 13 | Display units and coverage gaps. |
| `GenerationForm.tsx` | 13 | Choose concept or Q&A mode and export format. |
| `QuestionList.tsx` | 13 | Display rankings, reasons and practice labels. |
| `ChatPanel.tsx` | 13 | Display messages and cited answers. |

### frontend/src/pages/

| File | Phase | Responsibility |
|---|---|---|
| `LoginPage.tsx` | 13 | Handle student sign-in. |
| `DashboardPage.tsx` | 13 | List and create subject workspaces. |
| `WorkspacePage.tsx` | 13 | Combine uploads, progress, topics and generation controls. |
| `ResultsPage.tsx` | 13 | Show downloads, important questions and chat. |

### frontend/src/hooks/

| File | Phase | Responsibility |
|---|---|---|
| `useSession.ts` | 13 | Observe the current student session. |
| `useJobProgress.ts` | 13 | Poll until success or failure and stop on unmount. |

### frontend/src/services/

| File | Phase | Responsibility |
|---|---|---|
| `api.ts` | 13 | Send authenticated requests to FastAPI. |
| `supabase.ts` | 13 | Initialize browser authentication. |
| `workspaces.ts` | 13 | Fetch subject and topic data. |
| `documents.ts` | 13 | Request uploads and confirm completion. |
| `jobs.ts` | 13 | Fetch processing status. |
| `generation.ts` | 13 | Request guides, questions and downloads. |
| `chat.ts` | 13 | Submit follow-up questions. |

### frontend/src/stores/

| File | Phase | Responsibility |
|---|---|---|
| `workspaceStore.ts` | 13 | Track the selected workspace across screens. |

### frontend/src/types/

| File | Phase | Responsibility |
|---|---|---|
| `api.ts` | 13 | Describe API payloads and shared response types. |

### frontend/src/utils/

| File | Phase | Responsibility |
|---|---|---|
| `format.ts` | 13 | Format dates, file sizes and progress labels. |

### .github/workflows/

| File | Phase | Responsibility |
|---|---|---|
| `checks.yml` | 14 | Run backend tests and frontend checks without live model calls. |

