"""Запускает кодовые ячейки IduEdu.ipynb из любого рабочего каталога."""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
book = HERE/"IduEdu.ipynb"
namespace = {"__name__": "__main__", "PROJECT_ROOT": HERE.parents[1]}
for i, cell in enumerate(json.loads(book.read_bytes())["cells"], 1):
    if cell["cell_type"] == "code":
        exec(compile("".join(cell["source"]), f"{book.name}: {i}", "exec"), namespace)
