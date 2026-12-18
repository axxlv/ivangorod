"""Выполняет ячейки из консоли, сохраняя блокнот без изменений."""
import json
from pathlib import Path
import sys
sys.dont_write_bytecode=True
book=Path(__file__).with_name('Urbanomy.ipynb')
namespace={}
for i,cell in enumerate(json.loads(book.read_bytes())['cells'],1):
    if cell['cell_type']=='code':
        exec(compile(''.join(cell['source']),f'{book.name} • {i}','exec'),namespace)

