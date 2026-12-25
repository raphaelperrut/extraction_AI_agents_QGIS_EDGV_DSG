"""Gera em dist/ um zip para cada agente de extractor/ e reviewer/.

Uso: python empacotar.py
Um agente é uma subpasta que tem SKILL.md. A versão no nome do zip vem do
LEIA-ME.md ("Versão X.Y.Z"). O zip leva também a licença.
A pasta dentro do zip tem o nome da skill, para executor e revisor não se
misturarem ao descompactar.
Só depende da biblioteca padrão do Python.
"""
import re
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
        raiz = re.search(r"^name: *(\S+)", (pasta / "SKILL.md").read_text("utf-8"), re.M)[1]
        leia = pasta / "LEIA-ME.md"
        versao = re.search(r"Versão (\d+\.\d+\.\d+)", leia.read_text("utf-8")) if leia.exists() else None
        sufixo = f"_v{versao[1]}" if versao else ""
        destino = DIST / f"{grupo}_{pasta.name}{sufixo}.zip"
        with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
            for arq in sorted(pasta.rglob("*")):
                if arq.is_file() and "__pycache__" not in arq.parts:
                    z.write(arq, f"{raiz}/{arq.relative_to(pasta).as_posix()}")
            if not (pasta / "LICENSE").exists():
                z.write(RAIZ / "LICENSE", f"{raiz}/LICENSE")
        print(destino)


if __name__ == "__main__":
    main()
