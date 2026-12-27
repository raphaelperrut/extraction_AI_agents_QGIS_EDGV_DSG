"""Agentes especializados: o que há na pasta, o que há no repositório e a atualização do que falta.

Só usa a biblioteca padrão. Dentro do QGIS, baixa pela rede do QGIS (que respeita o proxy
configurado nele) e, se não der, pela do Python.
"""
import hashlib
import io
import json
import os
import re
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

LIMITE = 60 * 1024 * 1024
TAG = re.compile(r"^(extractor|reviewer)-(.+)-v(\d+\.\d+\.\d+)$")


def versao(texto):
    return tuple(int(x) for x in texto.split(".")) if texto else (0, 0, 0)


def nome_da_skill(grupo, subfase):
    return subfase if grupo == "extractor" else f"revisor-{subfase}"


def _pelo_qgis(url):
    from qgis.core import QgsBlockingNetworkRequest
    from qgis.PyQt.QtCore import QUrl
    from qgis.PyQt.QtNetwork import QNetworkRequest
    p = QNetworkRequest(QUrl(url))
    p.setRawHeader(b"User-Agent", b"orquestrador-edgv")
    r = QgsBlockingNetworkRequest()
    if r.get(p, True) != QgsBlockingNetworkRequest.ErrorCode.NoError:
        raise OSError(r.errorMessage())
    return bytes(r.reply().content())


def _pelo_python(url):
    p = urllib.request.Request(url, headers={"User-Agent": "orquestrador-edgv"})
    with urllib.request.urlopen(p, timeout=60) as r:
        return r.read(LIMITE + 1)


def baixar(url):
    if not url.startswith("https://"):
        raise ValueError("Só baixo por https.")
    erros = []
    for f in (_pelo_qgis, _pelo_python) if "qgis.core" in sys.modules else (_pelo_python,):
        try:
            d = f(url)
            if len(d) > LIMITE:
                raise OSError("arquivo maior que o esperado")
            return d
        except Exception as e:
            erros.append(str(e))
    raise OSError("; ".join(erros))


class Repositorio:
    def __init__(self, repo, pasta_do_orquestrador, baixar=baixar):
        self.repo = repo
        self.eu = Path(pasta_do_orquestrador).resolve()
        self.base = self.eu.parent
        self.baixar = baixar

    # ------------------------------------------------------------ na pasta
    def locais(self):
        """Agentes na pasta do orquestrador (ou um nível abaixo, como o Windows costuma descompactar)."""
        out = {}
        for s in sorted(self.base.glob("*/SKILL.md")) + sorted(self.base.glob("*/*/SKILL.md")):
            p = s.parent
            if p.resolve() == self.eu or any(x.startswith(".") for x in p.relative_to(self.base).parts):
                continue
            t = s.read_text("utf-8", errors="replace")
            nome = re.search(r"^name: *(\S+)", t, re.M)
            if not nome:
                continue
            desc = re.search(r"^description: *(.+)", t, re.M)
            leia = p / "LEIA-ME.md"
            v = re.search(r"Versão (\d+\.\d+\.\d+)", leia.read_text("utf-8", errors="replace")) if leia.exists() else None
            a = dict(versao=v[1] if v else None, pasta=str(p), descricao=desc[1].strip() if desc else "")
            velho = out.get(nome[1])
            if not velho or versao(a["versao"]) > versao(velho["versao"]):
                out[nome[1]] = a
        return out

    # ------------------------------------------------------- no repositório
    def publicados(self):
        """{(grupo, subfase): [versões publicadas, da mais nova para a mais antiga]}"""
        out, pagina = {}, 1
        while True:
            l = json.loads(self.baixar(f"https://api.github.com/repos/{self.repo}/releases?per_page=100&page={pagina}"))
            if not isinstance(l, list):
                raise OSError(l.get("message", "resposta inesperada do GitHub"))
            for r in l:
                m = TAG.match(r["tag_name"])
                if not m or r["draft"] or r["prerelease"]:
                    continue
                certo = f"{m[1]}_{m[2]}_v{m[3]}.zip"
                a = next((a for a in r["assets"] if a["name"] == certo), None)
                if a:
                    out.setdefault((m[1], m[2]), []).append(dict(versao=m[3], url=a["browser_download_url"], digest=a.get("digest")))
            if len(l) < 100:
                break
            pagina += 1
        for v in out.values():
            v.sort(key=lambda x: versao(x["versao"]), reverse=True)
        return out

    def _instalar(self, nome, pub, atual):
        d = self.baixar(pub["url"])
        if pub["digest"] and pub["digest"] != "sha256:" + hashlib.sha256(d).hexdigest():
            raise ValueError("o arquivo baixado não confere com o publicado (sha256)")
        destino = Path(atual["pasta"]) if atual else self.base / nome
        novo = destino.parent / f".{nome}.baixando"
        shutil.rmtree(novo, ignore_errors=True)
        try:
            with zipfile.ZipFile(io.BytesIO(d)) as z:
                raiz = (novo / nome).resolve()
                if sum(i.file_size for i in z.infolist()) > LIMITE:
                    raise ValueError("pacote maior que o esperado")
                for i in z.infolist():
                    alvo = (novo / i.filename).resolve()
                    if alvo != raiz and raiz not in alvo.parents:
                        raise ValueError(f"o pacote tem arquivo fora da pasta {nome}")
                z.extractall(novo)
            skill, leia = raiz / "SKILL.md", raiz / "LEIA-ME.md"
            n = re.search(r"^name: *(\S+)", skill.read_text("utf-8"), re.M) if skill.exists() else None
            v = re.search(r"Versão (\d+\.\d+\.\d+)", leia.read_text("utf-8")) if leia.exists() else None
            if not n or n[1] != nome or not v or v[1] != pub["versao"]:
                raise ValueError(f"o pacote não é {nome} {pub['versao']}: zip trocado na release?")
            if destino.exists():
                guarda = self.eu / ".anteriores"
                guarda.mkdir(exist_ok=True)
                for x in guarda.glob(f"{nome}_v*"):
                    shutil.rmtree(x)
                velho = guarda / f"{nome}_v{(atual or {}).get('versao') or 'sem-versao'}"
                os.replace(destino, velho)
                try:
                    os.replace(raiz, destino)
                except OSError:
                    os.replace(velho, destino)
                    raise
            else:
                os.replace(raiz, destino)
        finally:
            shutil.rmtree(novo, ignore_errors=True)
        # versão antiga já importada neste QGIS não pode continuar em uso
        for k, m in list(sys.modules.items()):
            f = getattr(m, "__file__", None)
            if f and destino.resolve() in Path(f).resolve().parents:
                del sys.modules[k]
        return str(destino)

    def sincronizar(self, grupo, so=None, minha_versao=None):
        """Baixa só o que falta ou está mais antigo que o repositório."""
        r = dict(baixados=[], atualizados=[], em_dia=[], problemas=[], repositorio=self.repo)
        loc = self.locais()
        prefixo = (lambda n: n.startswith("revisor-")) if grupo == "reviewer" else (lambda n: not n.startswith(("revisor-", "orquestrador-")))
        try:
            pubs = self.publicados()
        except Exception as e:
            r["problemas"].append(f"Não consegui consultar o repositório ({e}). Sigo com os agentes que já estão na pasta; pode haver versão mais nova.")
            r["em_dia"] = None
            r["na_pasta"] = {n: a["versao"] for n, a in loc.items() if prefixo(n)}
            return r
        for (g, sub), vs in sorted(pubs.items()):
            if g != grupo or (so and sub != so):
                continue
            if sub == "orquestrador":
                if minha_versao and versao(vs[0]["versao"]) > versao(minha_versao):
                    r["orquestrador_novo"] = f"Há versão {vs[0]['versao']} deste orquestrador (esta é a {minha_versao}). Avise o operador: {vs[0]['url']}"
                continue
            nome = nome_da_skill(g, sub)
            atual = loc.get(nome)
            if atual and versao(atual["versao"]) >= versao(vs[0]["versao"]):
                r["em_dia"].append(f"{nome} {atual['versao']}")
                continue
            for pub in vs:
                if atual and versao(pub["versao"]) <= versao(atual["versao"]):
                    break
                try:
                    self._instalar(nome, pub, atual)
                    if atual:
                        r["atualizados"].append(f"{nome} {atual['versao']} -> {pub['versao']}")
                    else:
                        r["baixados"].append(f"{nome} {pub['versao']}")
                    break
                except Exception as e:
                    r["problemas"].append(f"{nome} {pub['versao']}: {e}")
        r["na_pasta"] = {n: a["versao"] for n, a in self.locais().items() if prefixo(n)}
        return r
