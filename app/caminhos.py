"""Onde ficam os arquivos, rodando pelo Python ou pelo .exe do PyInstaller."""
import shutil
import sys
from pathlib import Path

NO_EXE = getattr(sys, "frozen", False)
# No .exe, templates e exemplos são extraídos em uma pasta temporária (_MEIPASS).
RECURSOS = Path(sys._MEIPASS) if NO_EXE else Path(__file__).resolve().parent.parent
REGRAS = RECURSOS / "config" / "regras_tributarias.json"

if NO_EXE:
    # As regras ficam ao lado do .exe, para poderem ser editadas.
    editavel = Path(sys.executable).parent / "regras_tributarias.json"
    try:
        if not editavel.exists():
            shutil.copyfile(REGRAS, editavel)
        REGRAS = editavel
    except OSError:
        pass  # pasta sem permissão de escrita: usa a cópia interna
