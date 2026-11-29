"""Execute the EDA notebook in a fresh kernel and save successful outputs.

Run from the repository root with its virtual environment:
    python scripts/run_eda.py
PostgreSQL must already contain the clean table; see README.
"""

from pathlib import Path

import nbformat
from nbclient import NotebookClient


def main():
    root = Path(__file__).resolve().parents[1]
    path = root / "notebooks" / "eda.ipynb"
    notebook = nbformat.read(path, as_version=4)
    NotebookClient(
        notebook, timeout=180, kernel_name="python3",
        resources={"metadata": {"path": str(root)}},
    ).execute()
    nbformat.write(notebook, path)
    print("Executed notebooks/eda.ipynb successfully; figures/ regenerated.")


if __name__ == "__main__":
    main()
