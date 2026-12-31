# PrepNexus · Document IR Specification (v1.0)

Every input file (`TXT`, `MD`, `PDF`, `PPTX`, `PPT`, `DOCX`, `PNG`, `JPG`, scanned PDF) is converted into this single normalized JSON structure during **Phase 2**. Later phases (chunking, topic knowledge base, exam analysis, study guide generation, rendering, and chatbot) read **Document IR** instead of format-specific parsers.

Schema implementation: [document_ir.py](file:///Users/manan/Desktop/Projects/PrepNexus/backend/app/schemas/document_ir.py)  
Integrity validator: [validation.py](file:///Users/manan/Desktop/Projects/PrepNexus/backend/app/document_intelligence/validation.py)

## 1. Coordinate System (Bounding Boxes)

All `bbox` coordinates are **normalized to `[0.0, 1.0]`** relative to the page/slide/image dimensions:

```json
{ "x0": 0.08, "y0": 0.15, "x1": 0.92, "y1": 0.55 }
```

- Origin `(0, 0)` is the **top-left** corner; `(1, 1)` is the **bottom-right** corner.
- Must satisfy `0 <= x0 <= x1 <= 1` and `0 <= y0 <= y1 <= 1`.
- Original page size is stored separately in `page.dimensions` (`width`, `height`, `unit`: `"pt" | "px" | "emu" | "chars"`).
- This makes spatial comparisons identical across PDFs, PPTX slides, and photos.

## 2. Top-Level Fields (`DocumentIR`)

| Field | Type | Description |
| :--- | :--- | :--- |
| `schema_version` | `string` | Fixed `"1.0"` |
| `document_id` | `string` | Stable document identifier |
| `filename` | `string` | Original file name (never overwritten) |
| `file_type` | `string` | Normalized extension (e.g. `txt`, `md`, `pdf`, `pptx`, `docx`, `png`, `jpg`) |
| `role` | `enum` | `faculty_material` · `past_paper` · `syllabus` |
| `sha256` | `string \| null` | Content checksum (optional in Phase 2 fixtures) |
| `page_count` | `int` | Must equal `len(pages)` |
| `pages` | `DocumentPage[]` | Ordered pages/slides (`page_number >= 1`, strictly ascending) |
| `assets` | `VisualAsset[]` | Extracted images, cropped diagrams, or rendered slides |
| `relationships` | `ElementRelationship[]` | Directed labelled links between element IDs |
| `warnings` | `DocumentWarning[]` | Document-level extraction warnings |
| `metadata` | `object` | Extra format-specific metadata (e.g. author, slide count, exam year) |

## 3. Supported Element Types

`heading` · `paragraph` · `list_item` · `table` · `equation` · `code` · `image` · `diagram` · `caption` · `header` · `footer`

Each `DocumentElement` has:
- Globally unique `id`
- `page_number` matching its parent page
- Strictly ascending `order` within the page (reading sequence)
- Optional `heading_level` (`1..6`), `parent_id` (hierarchy), `bbox`, `asset_id`, `table`, `language` (for `code`), `confidence` (`0..1` for OCR), and `extraction_method`

## 4. Supported Relationships

Directed edges (`source_id` → `target_id`):
- `caption_of` — caption element describes a figure/table
- `explains` — paragraph explains a diagram/equation/code block
- `references` — text cites a figure, table, or section
- `continues` — block continues from the previous page/slide
- `illustrates` — figure/diagram illustrates a concept/heading

## 5. Local Output Directory (Phase 2)

During Phase 2 local testing, outputs default to the git-ignored `local_data/` directory (overridable via `--output-dir`):
- IR JSON snapshots: `local_data/ir/<document_id>.json`
- Extracted visual assets: `local_data/extracted/<document_id>/<asset_file>`

## 6. Validation Rules (`validation.py`)

Errors (mark `is_valid = False`):
- `page_count` mismatch
- Duplicate or out-of-order `page_number`
- Duplicate `element.id` across the document
- `element.page_number` mismatch with parent page
- Duplicate or out-of-order `element.order` within a page
- Self-referencing or dangling `parent_id`
- Missing `asset_id` on `image`/`diagram` or dangling `asset_id` reference
- Self-referencing or dangling `relationship.source_id` / `target_id`

Warnings (keep `is_valid = True`, surfaced for review):
- Document has 0 pages or an empty/unreadable page
- Scanned page with low average OCR confidence (`< 0.60`)
- Unreferenced (orphan) asset in `assets[]`
- `table` element missing structured `table` data
