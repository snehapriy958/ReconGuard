"""Reproducibly rebuild the report JSON and its generated README table."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmarks.assemble_model_large_scale import main as assemble
from benchmarks.render_model_large_scale_readme import main as render

assemble()
render()
