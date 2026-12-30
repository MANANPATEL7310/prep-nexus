"""Check one 512-dim embedding response offline. No model is invoked."""
import json
import math
import sys
from pathlib import Path

EXPECTED_DIM = 512
EXPECTED_MODEL = "Qwen/Qwen3-Embedding-0.6B"


def check(data):
    if not isinstance(data, dict) or data.get("dimensions") != EXPECTED_DIM:
        raise ValueError(f"Expected dimensions equal to {EXPECTED_DIM}")
    if "model" in data and data["model"] != EXPECTED_MODEL:
        raise ValueError(f"Expected model '{EXPECTED_MODEL}', got '{data['model']}'")
    rows = data.get("embeddings")
    if not isinstance(rows, list) or len(rows) != 1:
        raise ValueError("Expected one embedding")
    if "count" in data and data["count"] != len(rows):
        raise ValueError(f"Expected count equal to {len(rows)}, got {data['count']}")
    vector = rows[0]
    if not isinstance(vector, list) or len(vector) != EXPECTED_DIM:
        raise ValueError(f"Expected {EXPECTED_DIM} values")
    if not all(type(x) in (float, int) and math.isfinite(x) for x in vector):
        raise ValueError("Expected finite numbers")
    norm = math.sqrt(sum(x * x for x in vector))
    if not (0.99 <= norm <= 1.01):
        raise ValueError(f"Expected L2-normalized vector (norm ~ 1.0), got {norm:.6f}")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        sys.exit("Usage: python3 modal_services/check_embedding.py [response.json]")
    try:
        if len(sys.argv) == 2:
            check(json.loads(Path(sys.argv[1]).read_text()))
            print("Response shape and L2 norm passed. Model quality was not checked.")
        else:
            check(
                {
                    "model": EXPECTED_MODEL,
                    "dimensions": EXPECTED_DIM,
                    "count": 1,
                    "embeddings": [[1.0] + [0.0] * (EXPECTED_DIM - 1)],
                }
            )
            print("Synthetic 512-dim example passed. No network or model was used.")
    except (OSError, ValueError, OverflowError) as error:
        sys.exit(str(error))
