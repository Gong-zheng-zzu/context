#!/usr/bin/env python3
"""Backward-compatible entry point for the evidence-friendly chart generator.

The project previously had two chart implementations with different metric
labels and axes.  Keep this command for existing workflows, but use the single
canonical implementation so rerunning it cannot restore misleading figures.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from generate_comparison_charts import main


if __name__ == "__main__":
    main()
