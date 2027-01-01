# -*- coding: utf-8 -*-
"""Revisão pelo método padrão, do começo ao fim, sem agente: duas perguntas curtas ao modelo por bloco; o resto é programa. Só grava flags.

    python padrao.py rodar --banco vias.gpkg --imagem mosaico.tif --area area.gpkg --saida <pasta> [--fonte ibge.gpkg ...] [--escala 50000]
    python padrao.py rodar --plano <pasta do executor> [--so A01-1,A01-2] [--refazer]     todos os blocos prontos, vários ao mesmo tempo
    python padrao.py resumo --plano <pasta>                                               flags, tokens e custo por bloco

Opções de rodar: --modelo sonnet, --teto 15 (dólares no total), --simultaneos 4, --camada infra_via_deslocamento_l.
No plano, a imagem, a escala, a moldura e o que o executor baixou do IBGE são achados sozinhos; o resultado fica em <bloco>/revisao_via.
Precisa do comando claude, já com a conta ligada. Sem ele (Codex, por exemplo), o agente faz as mesmas etapas pelo SKILL.md.
"""
import argparse
import concurrent.futures
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
SISTEMA = "Você é fotointérprete de cartas topográficas. Responda exatamente no formato pedido."
POR_PERGUNTA = 1.5                                         # teto em dólares de cada pergunta
ABRE, TELA = threading.Lock(), threading.Lock()            # uma sessão abre por vez; uma linha por vez na tela


class Pare(Exception):
    """Problema que vale para todos os blocos: não adianta abrir outro."""


def _diz(t):
    with TELA:
        print(t, flush=True)


def _le(arq):
    try:
        with open(arq, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _grava(arq, d):
    with open(arq, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)


def _claude():
    """(comando claude, PATH de antes do QGIS). No Windows o python-qgis.bat troca o PATH, e padrao.bat guarda o original em VIA_PATH."""
    casa, caminho = os.path.expanduser("~"), os.environ.get("VIA_PATH") or os.environ.get("PATH", "")
    extra = [os.path.join(casa, ".local", "bin"), os.path.join(os.environ.get("APPDATA") or casa, "npm")]
    return shutil.which("claude", path=os.pathsep.join([caminho] + extra)), caminho


def _chama(*args, codigo=None):
    r = subprocess.run([sys.executable, os.path.join(AQUI, "sem_janela.py"), *args], input=codigo, capture_output=True, text=True, encoding="utf-8", errors="replace", env=dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8"))
    return r.returncode, r.stdout + r.stderr


class Revisao:
    """Um banco: abre a sessão, pergunta duas vezes, grava as flags e fecha."""
    def __init__(self, nome, banco, imagens, area, saida, fontes=(), escala=25000, camada="infra_via_deslocamento_l", modelo="sonnet"):
        self.nome, self.banco, self.imagens, self.area, self.fontes = nome, banco, list(imagens), area, list(fontes)
        self.saida, self.escala, self.camada, self.modelo = saida, escala, camada, modelo
        self.sessao, self.revisao, self.uso = os.path.join(saida, "sessao"), os.path.join(saida, "revisao"), []

    def passo(self, expressao, antes=""):
        """Roda uma expressão na sessão. O resultado volta por arquivo, porque a saída da sessão é cortada quando é longa."""
        arq = os.path.join(self.saida, "passo.json")
        if os.path.exists(arq):
            os.remove(arq)
        c, t = _chama("rodar", "-", "--pasta", self.sessao, "--espera", "1200",
                      codigo=f"import json\n{antes}\nwith open({arq!r}, 'w', encoding='utf-8') as _f:\n    json.dump({expressao}, _f, ensure_ascii=False, default=str)\n")
        if c or not os.path.exists(arq) or not os.path.getsize(arq):
            with open(os.path.join(self.saida, "erro.txt"), "w", encoding="utf-8") as f:
                f.write(t)
            raise RuntimeError(" ".join(t.split())[-300:])
        r = _le(arq)
        os.remove(arq)
        if isinstance(r, dict) and r.get("erro"):
            raise RuntimeError(str(r["erro"]))
        return r

    def perguntar(self, p, nome):
        """Uma pergunta ao claude, que só pode ler as figuras. Resposta fora do formato: mais uma chance."""
        exe, caminho = _claude()
        amb = {k: x for k, x in os.environ.items() if not k.startswith(("CLAUDECODE", "PYTHON", "PROJ_", "GDAL_")) and k.upper() != "PATH"}
        amb["PATH"] = caminho
        texto = p["texto"] + "\n\nFiguras:\n" + "\n".join(f.replace("\\", "/") for f in p["figuras"])
        with open(os.path.join(self.revisao, f"pedido_{nome}.txt"), "w", encoding="utf-8") as f:
            f.write(texto)
        for vez in (1, 2):
            try:
                r = subprocess.run([exe, "-p", "--model", self.modelo, "--tools", "Read", "--allowedTools", "Read", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
                                    "--max-budget-usd", str(POR_PERGUNTA), "--output-format", "json", "--system-prompt", SISTEMA], input=texto, cwd=self.revisao, env=amb, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1500)
            except subprocess.TimeoutExpired:
                raise RuntimeError("o claude não respondeu em 25 min")
            try:
                j = json.loads(r.stdout)
            except ValueError:
                raise RuntimeError("claude falhou: " + (r.stderr or r.stdout)[:300])
            u, t = j.get("usage") or {}, str(j.get("result") or "")
            self.uso.append(dict(pergunta=nome, tokens=sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")), usd=j.get("total_cost_usd") or 0))
            if j.get("is_error"):
                raise RuntimeError("claude falhou: " + (t or str(j.get("subtype")))[:300])
            with open(os.path.join(self.revisao, f"resposta_{nome}.txt"), "w", encoding="utf-8") as f:
                f.write(t)
            try:
                json.loads(t[t.index("{"):t.rindex("}") + 1])
                return t
            except ValueError:
                continue
        raise RuntimeError("o modelo respondeu fora do formato duas vezes")

    def _abre(self):
        camadas = [x for p in [self.banco, self.area, *self.fontes, *self.imagens] for x in ("--camada", p)]
        for vez in range(60):                              # código 3: sem vaga ou sem memória agora; outra sessão pode estar fechando
            with ABRE:
                c, t = _chama("abrir", "--pasta", self.sessao, *camadas)
            if c == 0:
                return
            if c != 3 and vez >= 2:
                break
            time.sleep(10 if c == 3 else 3)
        raise RuntimeError("a sessão não abriu: " + " ".join(t.split())[-300:])

    def fazer(self):
        t0, erro, r = time.time(), None, {}
        if os.path.exists(self.revisao):                   # tentativa ou revisão anterior: guarda, não apaga
            shutil.move(self.revisao, os.path.join(self.saida, "anterior_" + time.strftime("%Y%m%d-%H%M%S")))
        os.makedirs(self.revisao)
        try:
            self._abre()
            d = self.passo("dict(r.definir(vias=%r, imagem=_im, area=_ar))" % self.camada, f"""from qgis.core import QgsProject, QgsVectorLayer, QgsWkbTypes
from via_rev import Revisor
import os
_c = list(QgsProject.instance().mapLayers().values())
_de = lambda p, poligono=False: next(c.id() for c in _c if os.path.normcase(os.path.abspath(c.source().split("|")[0])) == os.path.normcase(os.path.abspath(p)) and (not poligono or isinstance(c, QgsVectorLayer) and c.geometryType() == QgsWkbTypes.GeometryType.PolygonGeometry))
_im, _ar = _de({self.imagens[0]!r}), _de({self.area!r}, True)
r = Revisor({self.revisao!r}, escala={self.escala})""")
            if not d.get("vias"):
                raise RuntimeError("não há vias na área")
            if len(d.get("camadas_revisao") or []) < 3:
                raise RuntimeError("faltam as camadas aux_revisao_p, _l e _a no banco; crie com r.criar_camadas_revisao(caminho), como no SKILL.md")
            p = self.passo("r.rapido_partida()")
            resp = [self.perguntar(x, f"1_{i}") for i, x in enumerate(p["perguntas"], 1)]
            a = self.passo(f"r.rapido_aplicar({resp!r})")
            for i, x in enumerate(a["perguntas"], 1):
                resp = self.perguntar(x, "2")
            g = self.passo(f"r.rapido_fechar({(resp if a['perguntas'] else None)!r})")
            r = dict(vias=d["vias"], km=d["km"], janelas=p["janelas"], fontes=p["fontes"], flags=g["total"], por_camada=g["flags"], a_confirmar=g["pendencias"].get("a_triar", 0), vias_intactas=g["camada_de_vias_intacta"], relatorio=g["relatorio"])
        except Exception as x:
            erro = x
        finally:
            _chama("fechar", "--pasta", self.sessao, "--descartar")
        r.update(tokens=sum(u["tokens"] for u in self.uso), usd=round(sum(u["usd"] for u in self.uso), 4), min=round((time.time() - t0) / 60, 1))
        _grava(os.path.join(self.saida, "falhou.json" if erro else "resultado.json"), dict(r, **({"erro": str(erro)} if erro else {})))
        if erro:
            erro.usd = r["usd"]
            raise erro
        if os.path.exists(os.path.join(self.saida, "falhou.json")):
            os.remove(os.path.join(self.saida, "falhou.json"))
        return r


def do_plano(plano, so, refazer, camada, modelo):
    """Os blocos prontos do executor que ainda não têm revisão."""
    d = _le(os.path.join(plano, "plano.json"))
    if not d:
        raise Pare(f"não há plano.json em {plano}")
    if not d.get("imagem"):
        raise Pare("o plano não tem a imagem; revise cada banco com --banco, --imagem e --area")
    l = []
    for n in d["ordem"]:
        b, p = d["blocos"][n], os.path.join(plano, n)
        if b["situacao"] != "pronto" or so and n not in so and b.get("pai") not in so or not os.path.exists(os.path.join(p, n + ".gpkg")):
            continue
        saida = os.path.join(p, "revisao_via")
        if os.path.exists(os.path.join(saida, "resultado.json")) and not refazer:
            continue
        fontes = [x for k in ("ibge_faces", "ibge_bc250_*via_deslocamento*", "ibge_bc250_*trecho_rodoviario*") for x in sorted(glob.glob(os.path.join(glob.escape(p), "tarefa", k + ".geojson")))]
        l.append(Revisao(n, os.path.join(p, n + ".gpkg"), d["imagem"], os.path.join(p, "area.gpkg"), saida, fontes, d["escala"], camada, modelo))
    return l


def rodar(l, teto, simultaneos):
    if not l:
        print("Nada a fazer: nenhum bloco pronto sem revisão. Para revisar de novo, use --refazer.")
        return 0
    if not _claude()[0]:
        print("Comando claude não encontrado. Sem ele, o agente faz as mesmas etapas pelo SKILL.md.")
        return 1
    _diz(f"{len(l)} a revisar, até {simultaneos} ao mesmo tempo.")
    gasto, feitos, seguidos, motivo, ruins, vivos, fila, t0 = 0.0, 0, 0, None, [], {}, list(l), time.time()
    with concurrent.futures.ThreadPoolExecutor(simultaneos) as ex:
        while vivos or fila and not motivo:
            while fila and not motivo and len(vivos) < simultaneos:
                v = fila.pop(0)
                os.makedirs(v.saida, exist_ok=True)
                vivos[ex.submit(v.fazer)] = v
            for f in concurrent.futures.wait(vivos, return_when=concurrent.futures.FIRST_COMPLETED)[0]:
                v = vivos.pop(f)
                try:
                    r = f.result()
                    feitos, seguidos, gasto = feitos + 1, 0, gasto + r["usd"]
                    _diz(f"[{feitos}] {v.nome}: {r['flags']} flags ({r['a_confirmar']} a confirmar) em {r['vias']} vias, {r['tokens']} tokens, US$ {r['usd']:.2f}, {r['min']} min" + ("" if r["fontes"] else ", sem dado do IBGE para comparar") + ("" if r["vias_intactas"] else ", ATENÇÃO: A CAMADA DE VIAS MUDOU"))
                except Exception as x:
                    gasto, seguidos = gasto + getattr(x, "usd", 0), seguidos + 1
                    ruins.append(v.nome)
                    _diz(f"ERRO {v.nome}: {x}")
                    if seguidos >= 3:
                        motivo = "3 erros seguidos: limite de uso ou problema geral"
                if gasto >= teto and fila and not motivo:
                    motivo = f"teto de US$ {teto:.2f} atingido (--teto muda)"
    print(f"Fim em {(time.time() - t0) / 60:.0f} min: {feitos} prontos, {len(ruins)} com erro, US$ {gasto:.2f}.")
    if motivo:
        print("PAROU:", motivo)
    if ruins or motivo:
        print("Repita o comando para continuar; os prontos não se refazem.")
    if len(l) == 1 and feitos:
        print("Relatório:", r["relatorio"])
    return 1 if ruins or motivo else 0


def resumo(plano):
    L, S = ["| Bloco | Vias | Flags | A confirmar | Tokens | US$ | min |", "|---|---|---|---|---|---|---|"], [0] * 6
    for n in _le(os.path.join(plano, "plano.json")).get("ordem", []):
        r = _le(os.path.join(plano, n, "revisao_via", "resultado.json"))
        if r:
            S = [a + b for a, b in zip(S, (1, r["vias"], r["flags"], r["a_confirmar"], r["tokens"], r["usd"]))]
            L.append(f"| {n} | {r['vias']} | {r['flags']} | {r['a_confirmar']} | {r['tokens']} | {r['usd']:.3f} | {r['min']} |")
    if S[0]:
        L.append(f"| Total ({S[0]}) | {S[1]} | {S[2]} | {S[3]} | {S[4]} | {S[5]:.2f} | |")
        with open(os.path.join(plano, "revisao_via.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(L) + "\n")
    print("\n".join(L) if len(L) < 45 else L[-1])
    return 0


def main():
    for f in (sys.stdout, sys.stderr):
        if hasattr(f, "reconfigure"):
            f.reconfigure(encoding="utf-8", errors="replace")
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("acao", choices=["rodar", "resumo"])
    for x in ("plano", "so", "banco", "area", "saida"):
        a.add_argument("--" + x)
    a.add_argument("--imagem", action="append", default=[])
    a.add_argument("--fonte", action="append", default=[])
    a.add_argument("--escala", type=int, default=25000)
    a.add_argument("--camada", default="infra_via_deslocamento_l")
    a.add_argument("--modelo", default="sonnet")
    a.add_argument("--teto", type=float, default=15.0)
    a.add_argument("--simultaneos", type=int, choices=range(1, 13), default=4)
    a.add_argument("--refazer", action="store_true")
    o = a.parse_args()
    if o.plano:
        plano = os.path.abspath(o.plano)
        if o.acao == "resumo":
            return resumo(plano)
        try:
            l = do_plano(plano, {x.strip() for x in (o.so or "").split(",") if x.strip()}, o.refazer, o.camada, o.modelo)
        except Pare as x:
            print("PARE:", x)
            return 1
    else:
        if o.acao == "resumo" or not (o.banco and o.imagem and o.area and o.saida):
            a.error("use --plano, ou --banco, --imagem, --area e --saida")
        falta = [p for p in [o.banco, o.area, *o.imagem, *o.fonte] if not os.path.exists(p)]
        if falta:
            print("Arquivo não encontrado:", ", ".join(falta))
            return 1
        b = [os.path.abspath(p) for p in (o.banco, o.area, o.saida)]
        l = [Revisao(os.path.splitext(os.path.basename(b[0]))[0], b[0], [os.path.abspath(p) for p in o.imagem], b[1], b[2], [os.path.abspath(p) for p in o.fonte], o.escala, o.camada, o.modelo)]
    return rodar(l, o.teto, o.simultaneos)


if __name__ == "__main__":
    sys.exit(main())
