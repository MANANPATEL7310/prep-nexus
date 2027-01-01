Decide whether a **visual aid** helps explain the given topic section, preferring **original extracted figures** over generated diagrams.

Rules:
- Reply **ONLY** with valid JSON: `{"visual_type": "original_figure|mermaid_diagram|table|none", "title": "...", "mermaid_spec": null|"...", "rationale": "..."}`.
- Choose `original_figure` whenever a relevant extracted figure ID is already provided.
- Choose `mermaid_diagram` only for processes, flows, architectures, state transitions, or sequences where no original figure exists.
- Keep diagrams simple (`flowchart TD` or `sequenceDiagram`, ≤ 8 nodes).
- Choose `none` if text alone explains the topic cleanly.
