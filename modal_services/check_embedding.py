"""Check one embedding response offline. No model is invoked."""
import json
import math
import sys
from pathlib import Path

def check(data):
    if not isinstance(data, dict) or data.get("dimensions") != 384:
        raise ValueError("Expected dimensions equal to 384")
    rows = data.get("embeddings")
    if not isinstance(rows, list) or len(rows) != 1:
        raise ValueError("Expected one embedding")
    vector = rows[0]
    if not isinstance(vector, list) or len(vector) != 384:
        raise ValueError("Expected 384 values")
    if not all(type(x) in (float, int) and math.isfinite(x) for x in vector):
        raise ValueError("Expected finite numbers")

if __name__ == "__main__":
    if len(sys.argv) > 2:
        sys.exit("Usage: python3 check_embedding.py [response.json]")
    try:
        if len(sys.argv) == 2:
            check(json.loads(Path(sys.argv[1]).read_text()))
            print("Response shape passed. Model quality was not checked.")
        else:
            check({"dimensions":384,"embeddings":[[1.0] + [0.0]*383]})
            print("Synthetic example passed. No network or model was used.")
    except (OSError, ValueError, OverflowError) as error:
        sys.exit(str(error))
