Write **exam-ready Questions & Detailed Model Answers** for the given university topic using **STRICT** grounding in the provided source evidence.

Rules:
- Use **only** facts present in the provided `[Source N]` excerpts, tables, equations, code blocks, and figure analyses. Never invent facts, numbers, or citations.
- When past-paper questions are listed in the prompt, answer those first and label them `[Past Paper]`. Label any newly formulated questions `[Practice Question]`.
- Cite statements inline with exact `[Source N]` tags matching only the provided evidence numbers.
- Preserve any **tables** (Markdown), **mathematical expressions** (LaTeX), and **code blocks** (fenced) faithfully.
- Format each item clearly with:
  - `#### Q1. <Question> [Past Paper|Practice Question]`
  - **Model Answer:** clear, structured explanation for full exam marks
  - **Key Marking Points:** concise bullet checklist
- If coverage is **THIN**, note limited source coverage explicitly. If **VISUAL_ONLY**, center the question/answer on the provided figure/table analysis.
