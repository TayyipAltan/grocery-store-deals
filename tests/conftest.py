import sys
from pathlib import Path

# Making the package directry importable
EXTRACTION_DIR = Path(__file__).parents[1] / "src" / "extraction"
sys.path.insert(0, str(EXTRACTION_DIR))