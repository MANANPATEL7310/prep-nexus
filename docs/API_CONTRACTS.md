# Model Inference Contracts

## 1. Embedding Service (`Qwen/Qwen3-Embedding-0.6B`, CPU)

Proposed authenticated `POST /embed` accepts:

```json
{
  "texts": ["Explain TCP three-way handshake"],
  "input_type": "query"
}
```

- `texts`: non-empty list of strings; reject empty requests and cap batch size before calling the model.
- `input_type`: optional (`"document"` default or `"query"`). For `"query"`, prepend the model's short retrieval task instruction before encoding; leave `"document"` chunks uninstructed.
- Output: JSON object containing:
  - `embeddings`: one array of **512** finite, L2-normalized floats per input in order (Matryoshka-truncated from native 1024 dimensions).
  - `dimensions`: `512`.
  - `model`: `"Qwen/Qwen3-Embedding-0.6B"`.
- The offline checker validates shape and numeric finiteness for one input.

## 2. Unified Multimodal Service (`Qwen/Qwen3.5-9B`, L4 GPU, FP8/INT8)

Proposed authenticated inference endpoint handles **both** text generation and vision/diagram analysis using one horizontally scaled `Qwen/Qwen3.5-9B` model:

- Accepts text messages/prompts, optional base64/URL image inputs (diagrams, slides, scanned exam pages), `mode` (`"text"` or `"vision"`), `max_tokens`, and optional `enable_thinking` (default `false` for structured extraction/formatting to control token cost and latency).
- Returns generated text (or validated structured JSON where requested), token usage counts, latency metadata, and model identifier.
- Scales horizontally via Modal container replicas and continuous batching (vLLM/SGLang) under heavy load; never falls back to older/smaller checkpoints.
- Backend clients (`text_client.py` and `vision_client.py`) stay logically separated and call this configured endpoint via `ai_gateway.py`.
