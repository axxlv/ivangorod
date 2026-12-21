"""Перезапуск блокнота из корня проекта без Jupyter."""
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True


def run():
    doc = json.loads((HERE/"Urbanomy.ipynb").read_text(encoding="utf-8"))
    namespace = {"__name__":"__main__"}
    for i, cell in enumerate(doc["cells"]):
        if cell["cell_type"]=="code":
            exec(compile("".join(cell["source"]), f"Urbanomy.ipynb cell {i+1}", "exec"), namespace)


if __name__=="__main__":
    run()
