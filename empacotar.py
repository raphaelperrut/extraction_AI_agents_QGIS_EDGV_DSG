"""Gera em dist/ um zip para cada agente de extractor/ e reviewer/.

Uso: python empacotar.py
Um agente é uma subpasta que tem SKILL.md. O zip leva também a licença.
Só depende da biblioteca padrão do Python.
"""
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
GRUPOS = ("extractor", "reviewer")
DIST = RAIZ / "dist"


def main():
    agentes = [(grupo, skill.parent) for grupo in GRUPOS
               for skill in sorted((RAIZ / grupo).glob("*/SKILL.md"))]
    if not agentes:
        print("Nenhum agente encontrado em extractor/ ou reviewer/.")
        return
    DIST.mkdir(exist_ok=True)
    for grupo, pasta in agentes:
        destino = DIST / f"{grupo}_{pasta.name}.zip"
        with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
            for arq in sorted(pasta.rglob("*")):
                if arq.is_file() and "__pycache__" not in arq.parts:
                    z.write(arq, f"{pasta.name}/{arq.relative_to(pasta).as_posix()}")
            if not (pasta / "LICENSE").exists():
                z.write(RAIZ / "LICENSE", f"{pasta.name}/LICENSE")
        print(destino)


if __name__ == "__main__":
    main()
