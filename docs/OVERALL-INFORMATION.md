
### Project context :

```
# PROJECT CONTEXT — AI-Powered Exam Preparation Platform

## 1. Project Overview

We are developing a cloud-based AI-powered examination preparation
platform primarily designed for university and college students.

The application will accept multiple academic documents, understand
their textual and visual content, organize the extracted knowledge
into a centralized subject-specific knowledge base, and generate
comprehensive examination-oriented study material, important
examination questions and an interactive AI study assistant.

The current objective is to build a fully functional working
prototype with a modular, maintainable and extensible architecture.

We are targeting zero recurring expenditure by utilizing available
free-tier cloud services, pretrained open-weight AI models and
open-source software within their respective usage and licensing
conditions.

The application must not require students or developers to execute
large AI models on their local devices.

## 2. Problem Statement

University students generally receive academic reading materials
in multiple independent documents such as presentation slides,
PDFs, handwritten notes, textbooks and previous-year papers.

A single subject may contain five or more units distributed across
multiple documents.

Students frequently upload these documents to general-purpose
AI chatbots and individually request explanations of different
concepts.

This creates several problems:

- Fragmented explanations across multiple conversations.
- Incomplete coverage of the examination syllabus.
- Repeated concepts across different faculty documents.
- Difficulty identifying important examination questions.
- Loss of relationships between diagrams and textual explanations.
- Missing tables, equations and other visual information.
- Difficulty combining related concepts from different documents.
- Repeated manual prompting.
- Difficulty preparing one comprehensive examination-oriented
  reading resource.
- Limited traceability between generated explanations and original
  faculty material.

Our application will address these problems through systematic
document processing, knowledge organization, previous-year
question analysis and automated study material generation.

## 3. Target Users

- University students.
- College students.
- Students preparing for internal examinations.
- Students preparing for mid-semester examinations.
- Students preparing for end-semester examinations.

## 4. Application Inputs

### 4.1 Faculty Reading Material

Required input.

The student can upload multiple documents in the following formats:

- PDF
- PPT
- PPTX
- DOCX
- Markdown
- TXT
- PNG
- JPG
- JPEG

Documents may contain:

- Headings and subheadings.
- Paragraphs.
- Bullet points.
- Tables.
- Mathematical equations.
- Programming code.
- Architecture diagrams.
- Flowcharts.
- Graphs.
- Screenshots.
- Scanned academic content.
- PowerPoint diagrams constructed using shapes and connectors.

### 4.2 Previous-Year Examination Papers

Optional input.

Students can upload examination papers covering up to five
previous academic years.

The application will extract:

- Examination year.
- Examination type.
- Question numbers.
- Individual questions and subquestions.
- Historical marks.
- Internal choices.
- Question categories.
- Related units and topics.
- Repeated questions and concepts.

Historical examination papers will help determine examination
importance and generate expected question variations.

### 4.3 Official Syllabus

Optional but recommended input.

The application will use the official syllabus to:

- Identify units and topics.
- Determine examination scope.
- Map faculty content against syllabus requirements.
- Identify missing or partially covered topics.
- Organize generated study material.

If a syllabus is unavailable, the application will construct a
provisional subject outline from the uploaded faculty material.

### 4.4 Student Preferences

- Subject name.
- University name.
- Semester.
- Examination type.
- Selected units.
- Explanation language.
- Explanation depth.
- Study material generation mode.
- Include original diagrams.
- Include generated diagrams.
- Include examples.
- Include previous-year questions.
- Enable or disable supplementary web searching.

## 5. Expected Outputs

The platform will provide three primary outputs.

### Output 1 — Comprehensive Study Material

Students can select one of two generation modes.

#### Mode A — Concept-by-Concept Explanation

Generate a consolidated academic document organized by units,
topics and subtopics.

Depending on the nature of each topic, the document can contain:

- Definitions.
- Prerequisite concepts.
- Detailed explanations.
- Step-by-step working.
- Original faculty diagrams.
- Additional generated diagrams.
- Tables and comparisons.
- Mathematical equations.
- Solved numerical examples.
- Programming examples.
- Real-world examples.
- Advantages and limitations.
- Important examination points.
- Related previous-year questions.
- Original source references.

Related information from multiple academic documents must be
combined while preserving individual source references.

#### Mode B — Question-Answer Format

Generate structured examination-oriented questions and answers
organized by units and topics.

Include:

- Short-answer questions.
- Long-answer questions.
- Marks-appropriate explanations where relevant.
- Definition-based questions.
- Comparison questions.
- Diagram-based questions.
- Numerical questions.
- Application-based questions.
- Previously asked examination questions.
- Additional important questions.

The final study material should be available as a professionally
formatted PDF and editable DOCX document.

### Output 2 — Ranked Important Examination Questions

Generate a prioritized list of important examination questions
using previous-year papers, current syllabus and faculty material.

The output will contain three categories:

1. Frequently asked previous-year questions.
2. Expected variations of previously asked questions.
3. New important questions generated from current faculty material.

Initial importance factors include:

- Historical question frequency.
- Historical marks weightage.
- Faculty material emphasis.
- Current syllabus relevance.
- Recent examination trends.
- Conceptual importance.

Display question priority, historical references and reasons
for recommending each question.

Priorities should represent revision importance without claiming
guaranteed examination probabilities.

If previous-year papers are unavailable, generate important
questions using available faculty material and syllabus information.

We are NOT constructing a complete examination paper.

There is no requirement to organize examination sections,
calculate a complete paper's marks or reproduce an examination
paper blueprint.

The output is an important question list and downloadable PDF.

### Output 3 — Interactive AI Study Assistant

Provide a subject-specific conversational AI assistant that can
answer follow-up questions using:

- Original uploaded faculty material.
- Previous-year papers.
- Extracted document content.
- Original diagrams.
- Generated study material.
- Generated important questions.
- Previous conversation history.
- Approved supplementary information.

The chatbot should support:

- Concept explanations.
- Simplified explanations.
- Follow-up questions.
- Diagram explanations.
- Question-answer conversion.
- Specific slide and page references.
- Examination-oriented explanations.
- Original source citations.
- Streaming responses where supported.

## 6. Core Document Processing Architecture

Every supported input document must be converted into a common
Document Intermediate Representation (Document IR).

The normalized representation must preserve:

- Original document identity.
- Document role.
- Page or slide number.
- Individual element IDs.
- Element types.
- Heading hierarchy.
- Parent-child relationships.
- Reading order.
- Text content.
- Tables.
- Equations.
- Original image references.
- Bounding box coordinates.
- Relationships between textual and visual content.
- Extraction method and quality warnings.

The Document IR will combine:

- Tree structures for hierarchy.
- Ordered lists for reading sequence.
- Directed labelled relationships for semantic associations.
- Unique identifiers for element references.

Important element relationships include:

- caption_of
- explains
- references
- continues
- illustrates

The system should identify relationships using:

- Native document structure.
- Spatial positioning.
- Bounding box analysis.
- Textual references.
- Semantic similarity.
- Vision Language Model analysis when required.

Preserve the original document independently of the normalized
representation.

## 7. Centralized Subject Knowledge Base

After document normalization, the system will identify and
organize academic knowledge across all uploaded documents.

The knowledge organization pipeline includes:

- Unit extraction.
- Topic extraction.
- Subtopic identification.
- Topic normalization.
- Topic alias identification.
- Duplicate topic detection.
- Related concept identification.
- Topic-to-source mapping.
- Topic-to-diagram mapping.
- Topic-to-examination-question mapping.
- Syllabus coverage analysis.

Example:

RPC, Remote Procedure Call and Remote Procedure Calls should
resolve to one canonical topic when they represent the same concept.

RPC Architecture and Marshalling should remain identifiable
subtopics where appropriate.

The centralized knowledge base will be shared by all three
primary application outputs.

## 8. AI Models and Providers

### Modal — Primary AI Infrastructure

Deploy pretrained Hugging Face models through Modal using a **two-model architecture** (chosen for consistent quality, lower cold-start/idle overhead, and cleaner horizontal scaling):

Finalized models:

1. `Qwen/Qwen3.5-9B` (L4 GPU, FP8/INT8, native multimodal)
   - Main text generation & study material generation.
   - Topic understanding & question generation.
   - Structured content & diagram code generation.
   - Image understanding, technical diagram interpretation, slide understanding, and visual document analysis.
   - Hybrid linear attention (Gated DeltaNet) with 262K native context and 201 languages.
   - Use `enable_thinking=false` by default for structured extraction/formatting to control token count and GPU cost; enable selectively for hard reasoning/numerical tasks.

2. `Qwen/Qwen3-Embedding-0.6B` (CPU, **512-dim** Matryoshka, L2-normalized)
   - Document embeddings & question embeddings.
   - Semantic retrieval, topic similarity, and previous-question similarity.
   - 32K context window, 100+ languages and code support.
   - Truncated from native 1024 dimensions to **512 dimensions** for compact `pgvector` storage; use short retrieval task instructions on queries only (not on documents).

#### Horizontal Scaling Strategy (Heavy Workload)

- Under heavy load, scale **`Qwen/Qwen3.5-9B` horizontally** via multiple Modal container replicas and continuous batching (vLLM/SGLang).
- Do **not** fall back to separate older/smaller models (`Qwen3-8B` + `Qwen3-VL-4B-Instruct`), which fragments GPU concurrency, degrades quality during peak exam usage, and multiplies cold-start/maintenance overhead.
- If heavy batch ingestion competes with interactive requests, isolate **job queues** (background vs. interactive) — or run two Modal deployments of the **same** `Qwen3.5-9B` model — rather than downgrading models.
- Offload lightweight interactive chat/classification to Groq to protect Modal GPU credits.

Use Modal GPU resources for `Qwen/Qwen3.5-9B` and CPU resources for `Qwen/Qwen3-Embedding-0.6B` and suitable lightweight operations.

Cache model weights using Modal Volumes.

### Groq

Use hosted inference APIs for lightweight and interactive tasks
within available free quotas.

Initial model candidates:

- openai/gpt-oss-20b
- openai/gpt-oss-120b

Responsibilities include classification, selected reasoning,
short responses and follow-up chatbot interactions.

### NVIDIA

Use available NVIDIA hosted inference models for specialized
internal testing and evaluation in accordance with provider terms.

The essential application workflow must remain functional without
NVIDIA availability.

### Optional Image Generation

Evaluate FLUX.1 Schnell for conceptual illustrations only when
required and computationally feasible.

Prefer programmatically generated diagrams for technically precise
educational content.

All AI model selections must be configurable and replaceable.

Do not hardcode provider-specific logic throughout the application.

## 9. Finalized Technology Stack

### Frontend

- React
- Vite
- TypeScript
- Tailwind CSS
- shadcn/ui
- Lucide React
- TanStack Query
- Zustand where required
- React Hook Form
- Zod
- React PDF or PDF.js

### Backend

- Python
- FastAPI
- Pydantic
- SQLAlchemy
- Alembic
- HTTPX
- Pytest
- Modal Python SDK

### Document Processing

- pdfplumber
- pypdfium2
- python-pptx
- python-docx
- LibreOffice
- markdown-it-py
- Tesseract OCR
- Pillow
- Docling or PaddleOCR where justified

### AI and Machine Learning

- PyTorch
- Hugging Face Transformers
- Sentence Transformers
- NumPy
- Scikit-learn
- Modal
- Groq
- NVIDIA APIs

### Document Generation

- Jinja2
- HTML and CSS
- Playwright
- Mermaid
- Graphviz
- Matplotlib
- KaTeX
- python-docx

### Infrastructure

- Vercel for frontend hosting.
- Render for FastAPI backend and worker hosting (with Modal CPU background functions as an optional escape hatch for heavy document-processing jobs).
- Modal GPU (L4, horizontally scaled) for `Qwen/Qwen3.5-9B` multimodal inference.
- Modal CPU for `Qwen/Qwen3-Embedding-0.6B` (512-dim) inference.
- Modal Volumes for model weights.
- Supabase Auth for authentication.
- Supabase PostgreSQL for structured application data.
- PostgreSQL pgvector extension for vector storage.
- Cloudflare R2 for file storage.
- GitHub for version control.
- Tavily for optional supplementary web research.

## 10. Storage Architecture

### Supabase PostgreSQL

Store:

- Student profiles.
- Subject workspaces.
- Student preferences.
- Uploaded document metadata.
- Document pages.
- Document elements.
- Element relationships.
- Visual asset metadata.
- Units and topics.
- Topic-source relationships.
- Previous-year examination papers and questions.
- Important question rankings.
- Generated document sections.
- Citations.
- Processing jobs.
- Conversations and messages.
- Model usage and cost records.
- Storage usage and reservations.

### pgvector

Store embeddings associated with:

- Faculty content chunks.
- Syllabus topics.
- Previous examination questions.
- Diagram descriptions.
- Generated study material.

Use **512-dimensional** vectors produced by `Qwen/Qwen3-Embedding-0.6B`
(Matryoshka-truncated from 1024 and L2-normalized) and keep the exact
same embedding configuration (including query instruction prefix for
queries only) for indexed content and retrieval queries.

### Cloudflare R2

Store:

- Original uploaded documents.
- Original extracted images and diagrams.
- Required slide and page previews.
- Optional normalized JSON snapshots.
- Generated diagrams.
- Generated PDF and DOCX files.

### Modal Volumes

Store:

- Pretrained model weights.
- Tokenizers.
- Model configurations.
- Reusable model cache.

Student documents must remain separate from persistent shared
model caches.

## 11. Application Workflow

1. Student registers or logs in.
2. Student creates a subject workspace.
3. Student uploads academic documents.
4. Backend validates and stores files.
5. Background document processing begins.
6. Documents are extracted and normalized.
7. Important diagrams are interpreted.
8. Content relationships are identified.
9. Text chunks and embeddings are generated.
10. Units and topics are extracted and normalized.
11. Related content from multiple documents is connected.
12. Previous examination papers are analyzed.
13. Syllabus coverage is calculated.
14. Student reviews the generated subject outline.
15. Student selects generation preferences.
16. Study material is generated systematically.
17. Important questions are generated and ranked.
18. Required diagrams and tables are assembled.
19. Generated content is validated.
20. PDF and DOCX files are rendered.
21. Generated resources are stored.
22. Student accesses generated resources and follow-up chatbot.

## 12. Development and Infrastructure Constraints

The application is a working prototype.

Prioritize simplicity, correctness, maintainability and
cost-effective execution.

Use a modular monolith with separately executable Modal functions
where required.

Initial proposed limits:

- Modal monthly workspace usage budget of $28.
- Modal application warning threshold of $25.
- Zero out-of-pocket spend limit where supported.
- Cloudflare R2 application storage warning at 8 GB.
- Cloudflare R2 application upload restriction at 9 GB.
- Controlled AI concurrency.
- One complete subject generation job at a time initially.
- Configurable file size and document limits.

Provider-level quotas and billing settings must be verified
independently. Application configuration alone does not enforce
provider billing limits.

Use caching, retries, checkpoints and reusable processing results.

Never expose provider credentials to the frontend.

Apply workspace ownership checks and authorization to all
document and retrieval operations.

## 13. Out of Scope for Initial Prototype

- Kubernetes
- Kafka
- Independent microservice architecture
- Custom model training
- Fine-tuning
- Multi-agent orchestration
- MCP infrastructure
- LangChain and LangGraph unless genuinely required later
- Dedicated vector database services
- Redis and Celery initially
- Personalized study planners
- Flashcards
- Mock examination evaluation
- Automatic handwritten answer evaluation
- Audio and video lecture generation
- Complete marks-organized examination paper construction

## 14. Development Approach

Development will happen incrementally.

Each phase must have:

- Clearly defined responsibilities.
- Explicit input and output contracts.
- Separate maintainable modules.
- Appropriate validation.
- Error handling.
- Automated tests.
- Integration tests where applicable.
- Documentation.
- Verifiable completion criteria.

Do not implement all project features simultaneously.

Do not assume that planned AI models have already been
benchmarked or that planned cloud services have already
been configured.

Do not introduce additional services, frameworks, providers
or architectural complexity without a demonstrated requirement.

This document provides project context only.

Wait for the individual development phase instructions before
implementing features.
```


```mermaid
flowchart TD
    A[Student] --> B[React Frontend]
    B --> C[FastAPI Backend]

    C --> D[Supabase]
    C --> E[Cloudflare R2]
    C --> F[AI Providers]

    D --> D1[PostgreSQL]
    D --> D2[pgvector]
    D --> D3[Authentication]

    E --> E1[Original Documents]
    E --> E2[Extracted Images]
    E --> E3[Generated Documents]

    F --> G[Modal]
    F --> H[Groq]
    F --> I[NVIDIA]

    G --> G1[Multimodal Model<br/>Qwen3.5-9B<br/>Text + Vision]
    G --> G2[Embedding Model<br/>Qwen3-Embedding-0.6B<br/>512-dim]

    G1 --> J[Modal Volume]
    G2 --> J
    
```

### Complete responsibility distribution:

|Task|Tool / Model|AI required?|
|---|---|---|
|Extract text from PDF|PyMuPDF|❌|
|Extract text from PPTX|python-pptx|❌|
|Extract text from DOCX|python-docx|❌|
|Read Markdown and TXT|Python|❌|
|Extract embedded images|PyMuPDF, python-pptx|❌|
|Identify complex diagram regions|Layout analysis, OpenCV, Vision model|Sometimes|
|Improve image quality|OpenCV|❌|
|Extract text from scanned images|Tesseract / PaddleOCR|OCR|
|Understand diagrams|Qwen3.5-9B (vision mode)|✅|
|Understand image relationships with text|Python rules + Qwen3.5-9B (vision mode)|Sometimes|
|Store images in Cloudflare R2|Boto3|❌|
|Normalize document structure|Python, Pydantic|❌|
|Understand and organize topics|Qwen3.5-9B (text mode)|✅|
|Generate embeddings|Qwen3-Embedding-0.6B (512-dim)|✅|
|Generate study material|Qwen3.5-9B (text mode)|✅|
|Decide whether a diagram is required|Qwen3.5-9B (text mode)|✅|
|Generate diagram instructions|Qwen3.5-9B (text mode)|✅|
|Draw technical diagrams|Mermaid, Graphviz|❌|
|Generate mathematical graphs|Matplotlib|❌|
|Generate original illustrative images|Image generation model|✅|
|Generate final PDF|WeasyPrint|❌|
|Generate final DOCX|python-docx|❌|

### Overall architecture

```mermaid
flowchart TD
    A[Student Request] --> B[FastAPI Backend]
    B --> C[Python Pipeline Orchestrator]

    C <--> D[Unified Multimodal LLM<br/>Qwen3.5-9B<br/>Text + Vision]

    C --> E[Document Intelligence]
    C --> F[Knowledge Processing]
    C --> G[Content Generation]
    C --> H[Storage Services]

    E --> E1[Python Parsers]
    E --> E2[OpenCV and OCR]
    E --> E3[Vision Model]

    F --> F1[Topic Normalization]
    F --> F2[Embedding Model]
    F --> F3[Exam Analysis]

    G --> G1[Text Generation]
    G --> G2[Diagram Tools]
    G --> G3[PDF and DOCX]

    H --> H1[Supabase]
    H --> H2[Cloudflare R2]

    E --> I[Job Status and Progress]
    F --> I
    G --> I
    H --> I
```


### FINAL PROJECT STRUCTURE

```
examprep-ai/
│
├── frontend/
│   ├── public/
│   ├── src/
│   │   ├── assets/
│   │   ├── components/
│   │   ├── features/
│   │   ├── pages/
│   │   ├── hooks/
│   │   ├── services/
│   │   ├── stores/
│   │   ├── types/
│   │   ├── utils/
│   │   └── App.tsx
│   │
│   ├── package.json
│   ├── vite.config.ts
│   └── .env.example
│
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   │
│   │   ├── api/
│   │   │   └── v1/
│   │   │
│   │   ├── core/
│   │   ├── database/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── repositories/
│   │   ├── services/
│   │   │
│   │   ├── providers/
│   │   │   ├── modal/
│   │   │   ├── groq/
│   │   │   ├── nvidia/
│   │   │   └── storage/
│   │   │
│   │   ├── document_intelligence/
│   │   ├── knowledge/
│   │   ├── retrieval/
│   │   ├── exam_analysis/
│   │   ├── generation/
│   │   ├── rendering/
│   │   ├── chatbot/
│   │   ├── prompts/
│   │   ├── pipelines/
│   │   └── utils/
│   │
│   ├── migrations/
│   ├── tests/
│   ├── scripts/
│   ├── requirements.txt
│   ├── alembic.ini
│   └── .env.example
│
├── modal_services/
│   ├── downloads/
│   │   ├── download_embedding.py   # Qwen/Qwen3-Embedding-0.6B
│   │   ├── download_text.py        # Qwen/Qwen3.5-9B (unified text + vision)
│   │   └── download_vision.py      # optional/deferred
│   │
│   ├── inference/
│   │   ├── embedding_api.py        # CPU, 512-dim L2-normalized
│   │   ├── text_api.py             # L4 GPU, Qwen3.5-9B (text + vision, autoscaled)
│   │   └── vision_api.py           # optional/deferred
│   │
│   ├── images.py
│   ├── volumes.py
│   ├── deploy.py
│   ├── requirements.txt
│   └── README.md
│
├── docs/
│   ├── PROJECT_CONTEXT.md
│   ├── ARCHITECTURE.md
│   ├── DATABASE.md
│   ├── DOCUMENT_IR.md
│   ├── API_CONTRACTS.md
│   ├── DEVELOPMENT_ROADMAP.md
│   └── DEVELOPMENT_PROGRESS.md
│
├── .github/
│   └── workflows/
│
├── AGENTS.md
├── .gitignore
└── README.md
```

Suppose a student uploads:

- `Unit1.pptx`
- `Unit2.pdf`
- `Unit3.pptx`
- `Unit4.pdf`
- `Unit5.pptx`
- `2024_exam.jpg`
- `2025_exam.pdf`

### Step 1 — Document intelligence

Extracts:

- Text
- Headings
- Tables
- Images
- Diagrams
- Page numbers
- Slide numbers
- Relationships between elements

Converts everything into our common Document IR JSON structure.

### Step 2 — Knowledge

Identifies academic topics.

For example, from Computer Networks material:

```
Computer Networks
    Data Link Layer
        Error Detection
            CRC
            Checksum
        Flow Control
            Stop and Wait
            Sliding Window
```

It also identifies when multiple documents discuss the same topic.

### Step 3 — Retrieval

Divides content into meaningful chunks, generates embeddings and stores them using pgvector.

When the student asks about CRC, it retrieves relevant content from all uploaded documents.

### Step 4 — Exam analysis

Processes previous examination papers.

For example, it might produce the following illustrative analysis.

|Topic|Papers containing topic|Priority|
|---|---|---|
|CRC|2024, 2025|High|
|Sliding Window|2024, 2025|High|
|Checksum|2025|Medium|

It then produces an important questions list with supporting reasons.

We are not generating a complete marks-organized examination paper.

### Step 5 — Generation

Generates detailed study material based on the student's selection.

- Concept-by-concept explanation.
- Question-and-answer format.

It systematically processes the identified topics so that units are less likely to be missed.

### Step 6 — Rendering

Combines:

- Generated explanations.
- Original diagrams.
- Generated diagrams.
- Tables.
- Mathematical expressions.
- Source references.

Produces downloadable PDF or DOCX documents.

### Step 7 — Chatbot

Allows students to ask follow-up questions based on their uploaded material and generated notes.

### Step 8 — Pipelines

Controls which modules execute and in which order.

For example:

```
def ingestion_pipeline(document):
    extracted = extract_document(document)

    normalized = normalize_document(extracted)

    validated = validate_document(normalized)

    save_document(validated)

    return validated
```

This is simplified pseudocode.

The pipeline coordinates the tasks while individual modules implement them.

---

# 8. How deployment will work

You will maintain **one GitHub repository with three independently deployable components.**

|GitHub directory|Deployment destination|Deployment method|
|---|---|---|
|`frontend/`|Vercel|Git integration|
|`backend/`|Render|Git integration|
|`modal_services/`|Modal|Modal CLI|
|`docs/`|GitHub only|No deployment|

For Modal, once we implement the deployment file, the deployment command can be as simple as:

```
cd modal_services

modal deploy deploy.py
```

For initial model downloading, our scripts can be designed to run using:

```
modal run downloads/download_embedding.py

modal run downloads/download_text.py
```

(`downloads/download_vision.py` is deferred/optional while `Qwen/Qwen3.5-9B` serves both text and vision.)

`modal run` creates a temporary execution, whereas `modal deploy` creates a persistent deployment. [Modal Docs](https://modal.com/docs/guide/apps?utm_source=chatgpt.com)

These commands assume we have implemented the corresponding Modal scripts and entrypoints.

You do not need a different GitHub repository for Modal.



---
# 10. Final development roadmap

Follow these phases sequentially.

## Phase 0 — Project initialization

Create only the initial project structure.

```
examprep-ai/
├── frontend/
├── backend/
├── modal_services/
├── docs/
├── .gitignore
├── AGENTS.md
└── README.md
```

Terminal commands for your MacBook:

```
mkdir examprep-ai

cd examprep-ai

git init

mkdir frontend backend modal_services docs

touch README.md AGENTS.md .gitignore
```

Write the project context, architecture and development roadmap.

**Completion criteria:** Project scope and responsibilities are clearly documented.

---

## Phase 1 — Modal model feasibility

Work exclusively inside `modal_services/`.

### Development order

1. Configure Modal authentication.
2. Configure workspace usage and spending limits.
3. Create a persistent model Volume.
4. Deploy the embedding model (`Qwen/Qwen3-Embedding-0.6B`, CPU, 512-dim) first.
5. Test embedding generation and shape/normalization (`check_embedding.py`).
6. Deploy the unified multimodal model (`Qwen/Qwen3.5-9B`, L4 GPU, FP8/INT8, horizontal autoscaling).
7. Test study material generation (text mode, with `enable_thinking=false` default).
8. Test diagram and scanned-page understanding (vision mode on the same `Qwen/Qwen3.5-9B` endpoint).
9. Test concurrent requests / horizontal replica scaling behavior.
10. Measure cold-start time, warm latency, and cost.

Use this order because the CPU embedding model is the smallest and validates the deployment workflow before spending GPU credits.

Record actual results.

|Model|Hardware|Response time|Cost|Quality|
|---|---|---|---|---|
|Qwen3-Embedding-0.6B (512-dim)|CPU (2 cores, 4096 MiB)|First call: 1543.3 ms; warm query: 354.22 ms; warm 3-doc batch: 255.85 ms|To record from dashboard|Passed (cosine: 0.6140 related / 0.4193 partial / 0.0419 unrelated)|
|Qwen3.5-9B (Text mode)|L4 / L40S GPU (FP8-dynamic, vLLM 0.36.0)|Cold total: 201.98s (init 127.80s); gen: 2.70s / 115 tok (~42.6 tok/s)|To record from dashboard|Passed (TCP 3-way handshake; thinking OFF verified: 0 reasoning tokens; 15.55 GiB total VRAM)|
|Qwen3.5-9B (Vision mode)|L4 / L40S GPU (FP8-dynamic, vLLM 0.36.0)|Client round-trip: 167.74s (check warm exec in logs); 400 tok generated|To record from dashboard|Passed (RPC diagram: accurate labels, arrows & uncertainty notes; use max_tokens 1024–1500 to avoid truncation)|

**Completion criteria:** You can send authenticated requests to both Modal services and receive valid 512-dim embeddings plus accurate text and diagram responses within acceptable cost and time.

Do not assume that sustained GPU usage will stay comfortably within the monthly free credits until benchmarking is complete.

---

## Phase 2 — Document intelligence

Work inside:

```
backend/app/document_intelligence/
```

Build support incrementally.

|Order|File format|
|---|---|
|1|TXT|
|2|Markdown|
|3|PDF with selectable text|
|4|PPTX|
|5|JPG and PNG|
|6|Scanned PDF|
|7|DOCX and legacy PPT|

Implement extraction, normalization, visual relationships and validation.

Initially save extracted results locally as JSON files for testing.

**Completion criteria:** Different document formats produce consistent Document IR JSON with source references and associated images.

---

## Phase 3 — Backend foundation

Implement:

```
backend/app/
├── main.py
├── api/
├── core/
├── database/
├── models/
├── schemas/
├── repositories/
└── services/
```

Set up:

- FastAPI.
- Supabase PostgreSQL.
- SQLAlchemy.
- Alembic migrations.
- Authentication.
- Workspace management.

**Completion criteria:** A student can authenticate and create a subject workspace.

---

## Phase 4 — File storage and uploading

Integrate Cloudflare R2.

Implement:

- File uploading.
- File validation.
- File deletion.
- Document metadata.
- Storage usage tracking.
- Storage restrictions.
- Previous paper image grouping.

**Completion criteria:** Students can upload and retrieve their documents securely.

---

## Phase 5 — AI provider integration

Create:

```
backend/app/providers/
├── modal/
├── groq/
├── nvidia/
└── storage/
```

Connect the backend with previously deployed Modal endpoints.

Add appropriate request limits, timeouts and usage tracking for each provider.

**Completion criteria:** Backend can access each required model through reusable functions.

---

## Phase 6 — Document processing integration

Connect the previous modules.

```mermaid
flowchart TD
    A[Student uploads file] --> B[Store in R2]
    B --> C[Create processing job]
    C --> D[Document intelligence]
    D --> E[Extract text and visuals]
    E --> F[Normalize Document IR]
    F --> G[Validate relationships]
    G --> H[Save structured data]
```

Track job status in PostgreSQL.

```
PENDING
PROCESSING
COMPLETED
FAILED
```

For long-running processing, use a durable background job mechanism. If Render's available resources are insufficient, move heavy document-processing jobs to Modal CPU workers without changing the model APIs.

**Completion criteria:** Uploading a document automatically produces stored, normalized content.

---

## Phase 7 — Retrieval system

Implement:

- Chunking.
- Embedding generation.
- pgvector storage.
- Semantic search.
- Keyword search.
- Hybrid search.
- Related image retrieval.

**Completion criteria:** A query retrieves relevant content from multiple documents with original source references.

---

## Phase 8 — Knowledge organization

Implement:

- Topic extraction.
- Topic normalization.
- Duplicate topic merging.
- Unit organization.
- Syllabus mapping when supplied.
- Coverage analysis.

**Completion criteria:** All uploaded faculty materials form one organized subject structure.

---

## Phase 9 — Previous year paper analysis

Implement:

- Question extraction.
- Image-based question paper processing.
- Question classification.
- Topic mapping.
- Frequency analysis.
- Important question ranking.
- Generation of additional practice questions from faculty material.

**Completion criteria:** The system generates an important questions list with understandable reasons.

---

## Phase 10 — Study material generation

Implement:

- Concept-wise generation.
- Question-answer generation.
- Section-wise content generation.
- Source references.
- Coverage validation.
- Original image selection.
- Generated technical diagrams.

**Completion criteria:** The system generates comprehensive, structured reading material across multiple units.

---

## Phase 11 — Document rendering

Implement PDF generation first, followed by DOCX.

Include:

- Cover page.
- Table of contents.
- Unit headings.
- Explanations.
- Tables.
- Diagrams.
- Source references.
- Page numbers.

**Completion criteria:** Both study material and important questions are downloadable.

---

## Phase 12 — Chatbot

Implement:

- Conversation management.
- Query understanding.
- Relevant content retrieval.
- Context preparation.
- Answer generation.
- Source citations.

**Completion criteria:** Students can ask follow-up questions about their uploaded materials.

---

## Phase 13 — Frontend development

Until this phase, you can test backend APIs through FastAPI Swagger UI and Postman.

Then build the complete frontend.

Required pages:

- Login and registration.
- Dashboard.
- Workspace.
- Document upload.
- Processing progress.
- Topic overview.
- Generation preferences.
- Generated documents.
- Important questions.
- Chat interface.

---

## Phase 14 — Testing and deployment

Test the complete application with your actual university reading material.

For example, use your Distributed Computing or Computer Networks subject.

Upload five units and previous examination papers.

Verify:

- Extraction accuracy.
- Missing topics.
- Diagram relationships.
- Generated answer quality.
- Important question relevance.
- Processing time.
- Model usage cost.
- Storage consumption.
- Student data isolation.

Then deploy the frontend and backend.