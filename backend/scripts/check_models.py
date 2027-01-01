"""CLI smoke tester for configured AI providers (reads backend/.env, prints no secrets).

Usage (from PrepNexus root):
    .venv/bin/python -m backend.scripts.check_models embed
    .venv/bin/python -m backend.scripts.check_models groq
    .venv/bin/python -m backend.scripts.check_models modal-text
"""

import argparse
import sys

from backend.app.providers.ai_gateway import AIGateway
from backend.app.schemas.inference import ChatMessage


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify configured AI provider clients.")
    parser.add_argument(
        "target",
        choices=("embed", "groq", "modal-text"),
        help="Which provider call to verify.",
    )
    args = parser.parse_args()
    gw = AIGateway()

    try:
        if args.target == "embed":
            res = gw.embed_texts(
                ["Explain TCP three-way handshake"],
                input_type="query",
            )
            print(
                f"OK embed | model={res.model} dims={res.dimensions} "
                f"count={res.count} latency_ms={res.latency_ms}"
            )
        elif args.target == "groq":
            res = gw.groq.generate(
                [ChatMessage(role="user", content="Define RPC in one concise sentence.")],
                max_tokens=120,
            )
            print(
                f"OK groq | model={res.model} in={res.input_tokens} "
                f"out={res.output_tokens} latency_ms={res.latency_ms}\n{res.content}"
            )
        elif args.target == "modal-text":
            res = gw.text.generate(
                [ChatMessage(role="user", content="Define RPC in one concise sentence.")],
                max_tokens=120,
            )
            print(
                f"OK modal-text | model={res.model} in={res.input_tokens} "
                f"out={res.output_tokens} latency_ms={res.latency_ms}\n{res.content}"
            )
        return 0
    except Exception as exc:
        print(f"FAIL {args.target}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
