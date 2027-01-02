# -*- coding: utf-8 -*-
"""Método padrão nos blocos de um plano ("blocos criar"), do começo ao fim, sem agente: duas ou três perguntas curtas ao modelo por bloco; o resto é programa.

    python padrao.py classificar --plano <pasta> [--metodo padrao|completo]     rural, mista ou urbana; bloco urbano grande vira quatro quartos
    python padrao.py rodar --plano <pasta> [--so A01-1,A01-2] [--modelo sonnet] [--teto 15]     faz os blocos, vários ao mesmo tempo, nunca vizinhos
    python padrao.py resumo --plano <pasta>                                     vias, quilômetros, tokens e custo por bloco

Rural: o modelo marca pontos e o programa traça. Urbana e mista: o programa monta as ruas do IBGE e o modelo confere na imagem, corrige e dá os atributos.
Método completo: nada é feito por aqui, o modelo desenha tudo (blocos proximo).
O bloco fica com a situação "rural" ou "urbano" no plano até ser feito. Para o modelo desenhar um deles: blocos liberar --bloco <bloco>.
Precisa do comando claude, já com a conta ligada. Sem ele (Codex, por exemplo), o agente faz as mesmas etapas pelo SKILL.md.
"""
import argparse
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import blocos  # noqa: E402

SISTEMA = "Você é fotointérprete de cartas topográficas. Responda exatamente no formato pedido."
MARCA = "@@"                                               # começo da linha em que a sessão devolve o resultado
FILA = ("rural", "urbano")                                # situação de quem espera por este programa
TERRA = .20                                                # parte da área a mais de 150 m de rua: daí em diante o quarto recebe também o método rural
MAIOR_AREA = 6e6                                           # m²: bloco com cidade maior que isso vira quatro


class Pare(Exception):
    """Problema que vale para todos os blocos: não adianta abrir outro."""


class Depois(Exception):
    """O bloco volta para a fila: não foi culpa dele."""


def _claude():
    """(comando claude, PATH de antes do QGIS). No Windows o python-qgis.bat troca o PATH, e rural.bat guarda o original em VIA_PATH."""
    casa, caminho = os.path.expanduser("~"), os.environ.get("VIA_PATH") or os.environ.get("PATH", "")
    extra = [os.path.join(casa, ".local", "bin"), os.path.join(os.environ.get("APPDATA") or casa, "npm")]
    return shutil.which("claude", path=os.pathsep.join([caminho] + extra)), caminho


# ============================================================ classificação
def classificar(plano, metodo="padrao"):
    """Baixa o que é do IBGE uma vez para todos e separa os blocos rurais."""
    d = blocos._le(plano)
    if metodo == "completo":
        with blocos._vez(plano):
            d = blocos._le(plano)
            for b in d["blocos"].values():
                if b["situacao"] in FILA:
                    b["situacao"] = "livre"
            d["metodo"] = "completo"
            blocos._grava(plano, d)
        print("Método completo: o modelo desenha em todos os blocos.")
        return 0
    blocos._qgis()
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsProject
    from via_dsg import Via
    from via_dsg.rural import classe, fracao_densa
    t = QgsCoordinateTransform(QgsCoordinateReferenceSystem(d["crs"]), QgsCoordinateReferenceSystem("EPSG:4674"), QgsProject.instance())
    cx = {n: t.transformBoundingBox(QgsGeometry.fromWkt(b["wkt"]).boundingBox()) for n, b in d["blocos"].items()}
    v = Via(os.path.join(plano, "_classificar"), escala=d["escala"])
    v.definir(area=[min(b.xMinimum() for b in cx.values()), min(b.yMinimum() for b in cx.values()), max(b.xMaximum() for b in cx.values()), max(b.yMaximum() for b in cx.values())])
    r = v.baixar_ibge()
    if "erro" in r:
        print(r["erro"], json.dumps(r["faltam"], ensure_ascii=False))
        return 1
    try:
        import numpy as np
        e = np.array(v._enderecos(), float).reshape(-1, 2)
    except Exception as x:
        print(f"PARE: os endereços do Censo não vieram, e sem eles não dá para dizer o que é rural: {str(x)[:300]}. Tente de novo, ou use --metodo completo se o operador quiser.")
        return 1
    para = QgsCoordinateReferenceSystem(d["crs"])

    def classe_de(wkt):
        g = QgsGeometry.fromWkt(wkt)
        b = t.transformBoundingBox(g.boundingBox())
        q = (b.xMinimum(), b.yMinimum(), b.xMaximum(), b.yMaximum())
        m = (e[:, 0] >= q[0]) & (e[:, 0] <= q[2]) & (e[:, 1] >= q[1]) & (e[:, 1] <= q[3])
        f = fracao_densa(e[m], q, g.boundingBox().width() * g.boundingBox().height() * blocos._metros(para, g) ** 2 / 1e6)
        return dict(classe=classe(f), parte_densa=round(f, 3))

    with blocos._vez(plano):
        d, quartos = blocos._le(plano), 0
        for n in list(d["ordem"]):
            b = d["blocos"][n]
            b.update(classe_de(b["wkt"]))
            if b["situacao"] not in FILA + ("livre",):
                continue
            g = QgsGeometry.fromWkt(b["wkt"])
            if b["classe"] != "rural" and g.area() * blocos._metros(para, g) ** 2 > MAIOR_AREA and not os.path.exists(blocos.banco(plano, n)):
                quartos += bool(_em_quartos(plano, d, n))
        for n in d["ordem"]:
            b = d["blocos"][n]
            if "classe" not in b or b.get("pai"):
                b.update(classe_de(b["wkt"]))
            if b["situacao"] in FILA + ("livre",):
                b["situacao"] = "rural" if b["classe"] == "rural" else "urbano"
        d["metodo"] = "padrao"
        blocos._grava(plano, d)
    if quartos:
        print(f"{quartos} blocos com cidade foram divididos em quartos (NO, NE, SO, SE), para as figuras caberem na pergunta.")
    for c, x in (("rural", "pelos pontos"), ("mista", "ruas do IBGE"), ("urbana", "ruas do IBGE")):
        l = [n for n in d["ordem"] if d["blocos"][n]["classe"] == c]
        print(f"{c} ({len(l)}), {x}: " + (", ".join(l[:40]) or "nenhum") + (f" e mais {len(l) - 40}" if len(l) > 40 else ""))
    print("Para fazer: padrao rodar")
    return 0


def _em_quartos(plano, d, n):
    """Troca o bloco n por quatro, no mesmo lugar da fila, e refaz os vizinhos. Devolve os nomes."""
    from qgis.core import QgsGeometry, QgsRectangle
    b = d["blocos"][n]
    g = QgsGeometry.fromWkt(b["wkt"])
    c = g.boundingBox()
    mx, my, novos = c.center().x(), c.center().y(), {}
    for s, r in (("NO", (c.xMinimum(), my, mx, c.yMaximum())), ("NE", (mx, my, c.xMaximum(), c.yMaximum())), ("SO", (c.xMinimum(), c.yMinimum(), mx, my)), ("SE", (mx, c.yMinimum(), c.xMaximum(), my))):
        q = g.intersection(QgsGeometry.fromRect(QgsRectangle(*r)))
        if not q.isEmpty() and q.area() > 0:
            novos[f"{n}-{s}"] = q
    if set(novos) & set(d["blocos"]):
        return []
    for k, q in novos.items():
        os.makedirs(os.path.join(plano, k), exist_ok=True)
        a = os.path.join(plano, k, "area.gpkg")
        if not os.path.exists(a):
            blocos._camada_nova(a, "area_do_bloco", "MultiPolygon" if q.isMultipart() else "Polygon", d["crs"], ["nome"], [(q, [k])])
    perto = max(c.width(), c.height()) * 1e-4
    velhos = {v: QgsGeometry.fromWkt(d["blocos"][v]["wkt"]) for v in b["vizinhos"]}
    for k, q in novos.items():
        v = [x for x in novos if x != k] + [x for x, h in velhos.items() if q.distance(h) <= perto]
        d["blocos"][k] = dict(wkt=q.asWkt(9), vizinhos=v, situacao=b["situacao"], pai=n)
    for v in velhos:
        d["blocos"][v]["vizinhos"] = [x for x in d["blocos"][v]["vizinhos"] if x != n] + [k for k in novos if v in d["blocos"][k]["vizinhos"]]
    i = d["ordem"].index(n)
    d["ordem"][i:i + 1] = list(novos)
    del d["blocos"][n]
    return list(novos)


# ============================================================== um bloco
def perguntar(pedido, pasta, modelo, teto):
    """Uma pergunta ao claude, que só pode ler as figuras. Devolve (resposta, uso)."""
    exe, caminho = _claude()
    if not exe:
        raise Pare("comando claude não encontrado")
    t0, amb = time.time(), {k: x for k, x in os.environ.items() if not k.startswith(("CLAUDECODE", "PYTHON", "PROJ_", "GDAL_")) and k.upper() != "PATH"}
    amb["PATH"] = caminho
    with open(pedido, encoding="utf-8") as f:
        texto = f.read()
    try:
        r = subprocess.run([exe, "-p", "--model", modelo, "--tools", "Read", "--allowedTools", "Read", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
                            "--max-budget-usd", str(teto), "--output-format", "json", "--system-prompt", SISTEMA], input=texto, cwd=pasta, env=amb, capture_output=True, text=True, encoding="utf-8", timeout=1500)
    except subprocess.TimeoutExpired:
        raise Depois("o claude não respondeu em 25 min")
    try:
        j = json.loads(r.stdout)
    except ValueError:
        raise Depois("claude falhou: " + (r.stderr or r.stdout)[:300])
    if j.get("is_error"):
        raise Depois("claude falhou: " + str(j.get("result"))[:300])
    u = j.get("usage", {})
    return j["result"], dict(tokens=sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")),
                             usd=round(j.get("total_cost_usd") or 0, 4), s=round(time.time() - t0))


def _chama(*args, codigo=None):
    r = subprocess.run([sys.executable, os.path.join(AQUI, "sem_janela.py"), *args], input=codigo, capture_output=True, text=True, encoding="utf-8", errors="replace", env=dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8"))
    return r.returncode, r.stdout + r.stderr


class Bloco:
    """Área rural: o modelo marca pontos, o programa traça. Três perguntas."""
    def __init__(self, plano, nome, d, modelo, teto):
        self.plano, self.nome, self.d, self.modelo, self.teto = plano, nome, d, modelo, teto
        self.pasta = os.path.join(plano, nome)
        self.sessao, self.tarefa, self.uso = os.path.join(self.pasta, "sessao"), os.path.join(self.pasta, "tarefa"), []

    def passo(self, expressao, antes=""):
        """Roda uma expressão na sessão do bloco e devolve o resultado dela."""
        c, t = _chama("rodar", "-", "--pasta", self.sessao, "--espera", "1200", codigo=f"import json\n{antes}\nprint({MARCA!r} + json.dumps({expressao}, ensure_ascii=False, default=str))\n")
        m = re.findall(rf"^{MARCA}(.*)$", t, re.M)
        if c or not m:
            with open(os.path.join(self.pasta, "erro.txt"), "w", encoding="utf-8") as f:
                f.write(t)
            raise RuntimeError(" ".join(t.split())[-300:])
        r = json.loads(m[-1])
        if isinstance(r, dict) and "PARE" in str(r.get("erro")):
            raise Pare("IBGE: " + json.dumps(r.get("faltam"), ensure_ascii=False)[:300])
        return r

    def etapa(self, funcao, r, n):
        """Pergunta, guarda a resposta e a entrega ao programa. Resposta fora do formato: mais uma chance."""
        for vez in (1, 2):
            texto, u = perguntar(r["pedido"], self.tarefa, self.modelo, self.teto)
            self.uso.append(dict(u, etapa=n))
            arq = os.path.join(self.tarefa, f"resposta_{n}.txt")
            with open(arq, "w", encoding="utf-8") as f:
                f.write(texto)
            x = self.passo(f"v.{funcao}(open({arq!r}, encoding='utf-8').read())")
            if "erro" not in x:
                return x
        raise RuntimeError(x["erro"])

    def _guarda(self):
        """Tentativa anterior: guarda, não apaga."""
        b = blocos.banco(self.plano, self.nome)
        velhos = [x for x in (self.sessao, self.tarefa, b, b + "-wal", b + "-shm") if os.path.exists(x)]
        if velhos:
            g = os.path.join(self.pasta, "anterior_" + time.strftime("%Y%m%d-%H%M%S"))
            os.makedirs(g, exist_ok=True)
            for x in velhos:
                shutil.move(x, g)

    def _abre(self):
        """Abre a sessão e cria o banco. Arquivo preso por um instante, no Windows: tenta de novo; aqui ainda não gastou nada."""
        for vez in (1, 2, 3):
            self._guarda()
            c, t = _chama("abrir", "--pasta", self.sessao, *[y for x in [*self.d["imagem"], os.path.join(self.pasta, "area.gpkg")] for y in ("--camada", x)])
            if c == 3:
                raise Depois("memória: " + t.strip()[:200])
            try:
                if c:
                    raise RuntimeError("a sessão não abriu: " + " ".join(t.split())[-300:])
                return self.passo("v.criar_banco(%r)" % blocos.banco(self.plano, self.nome), f"from via_dsg import Via\nv = Via({self.tarefa!r}, escala={self.d['escala']})")
            except RuntimeError as x:
                _chama("fechar", "--pasta", self.sessao, "--descartar")
                if vez == 3:
                    raise Depois(f"o banco não foi criado: {x}")
                time.sleep(5 * vez)

    def fazer(self):
        t0, feito = time.time(), False
        self._abre()
        try:
            r = self.passo(f'v.definir(imagem={self.d["imagem"][0]!r}, destino="infra_via_deslocamento_l", area="area_do_bloco")')
            if "erro" in r:
                raise Pare(r["erro"])                      # imagem que não serve não serve para nenhum bloco
            self.passo("v.baixar_ibge()")
            a = self.perguntas()
            g = self.passo("v.gravar(salvar=True, mesmo_com_pendencias=True)")
            if "erro" in g:
                raise RuntimeError(g["erro"] + " " + str(g.get("detalhe") or ""))
            feito = True
        finally:
            _chama("fechar", "--pasta", self.sessao, *([] if feito else ["--descartar"]))
            _grava(os.path.join(self.pasta, "uso.json"), dict(self.resumo(), min=round((time.time() - t0) / 60, 1)))
        r = dict(metodo=self.metodo, vias=g["vias"], **a, duvidas=g["para_o_revisor"].get("duvidas", 0), pendencias=g["pendencias"], dsgtools_sobrou=len((g.get("dsgtools") or {}).get("sobrou") or []),
                 **self.resumo(), min=round((time.time() - t0) / 60, 1))
        _grava(os.path.join(self.pasta, "resultado.json"), r)
        return r

    metodo = "rural"

    def perguntas(self):
        self.passo("v.escolher_metodo('rural')")
        r = self.passo("v.rural_marcar()")
        if "erro" in r:
            raise RuntimeError(r["erro"])
        r = self.etapa("rural_tracar", r, 1)
        r = self.etapa("rural_tracar", r, 2)
        if r.get("sem_via"):
            raise RuntimeError("sem feição")
        a = self.etapa("rural_atributos", r, 3)
        return dict(km=a["km"], trilhas_tiradas=a["trilhas"]["tiradas"], osm=a.get("osm"), divisa=a["divisa"])

    def resumo(self):
        return dict(tokens=sum(u["tokens"] for u in self.uso), usd=round(sum(u["usd"] for u in self.uso), 4), chamadas=len(self.uso))


class Urbano(Bloco):
    """Área urbana ou mista: o programa monta a malha do IBGE; o modelo confere na imagem, corrige e dá os atributos.

    Duas perguntas, e mais três do método rural se 20% ou mais do quarto não tem rua por perto."""
    metodo = "urbano"

    def perguntas(self):
        self.passo("v.escolher_metodo('urbano')")
        p = self.passo("v.urbano_partida()")
        if "erro" in p:
            raise RuntimeError(p["erro"])
        c = self.etapa("urbano_corrigir", p, 1)
        a = self.etapa("urbano_fechar", c, 2)
        fora = self.passo("v.sem_rua()")
        if fora >= TERRA:                                  # sobrou muita terra rural: o método rural completa, sem mexer nas ruas
            m = self.passo("v.rural_marcar(complemento=True)")
            if "erro" in m:
                raise RuntimeError(m["erro"])
            m = self.etapa("rural_tracar", m, 3)
            if not m.get("sem_via"):
                m = self.etapa("rural_tracar", m, 4)
            if not m.get("sem_via"):
                b = self.etapa("rural_atributos", m, 5)
                a.update(km=b["km"], divisa=b["divisa"], osm=b["osm"])
        return dict(sem_rua=fora, km=a["km"], km_programa=p["km"], correcoes=[c["feito"], a["feito"]], nao_aplicado=c["nao_aplicado"] + a["nao_aplicado"], osm=a["osm"], divisa=a["divisa"])


def _grava(arq, d):
    with open(arq, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)


# ================================================================ a fila
def _quer(B, n, so):
    """O bloco está no pedido --so, pelo nome dele ou pelo do bloco de que é quarto."""
    return not so or n in so or B[n].get("pai") in so


def _reserva(plano, so):
    """O próximo bloco da fila que não é vizinho de nenhum em andamento, ou None. Conta também os que os agentes estão fazendo."""
    with blocos._vez(plano):
        d = blocos._le(plano)
        B = d["blocos"]
        rodando = {n for n in B if B[n]["situacao"] == "rodando"}
        fila = [n for n in d["ordem"] if B[n]["situacao"] in FILA and _quer(B, n, so)]
        pode = [n for n in fila if not rodando & set(B[n]["vizinhos"])] if len(rodando) < d["simultaneos"] else []
        n = max(pode[:12], key=lambda n: sum(B[v]["situacao"] in FILA for v in B[n]["vizinhos"]), default=None)
        if n:
            B[n].update(situacao="rodando", inicio=time.strftime("%Y-%m-%d %H:%M:%S"))
            blocos._grava(plano, d)
    if n:
        pts = blocos._pontas_vizinhas(plano, d, n)
        if pts:
            from qgis.core import QgsGeometry
            blocos._camada_nova(os.path.join(plano, n, "area.gpkg"), "divisa_vizinhos", "Point", d["crs"], ["bloco", "camada", "atributos"],
                                [(QgsGeometry.fromPointXY(p), [v, c, json.dumps(at, ensure_ascii=False, default=str)]) for p, v, c, at in pts], novo=False)
    return n, d, len(fila)


def _refaz(plano, so):
    """Bloco que falhou volta para a fila quando o comando é repetido. O que não tem nenhuma via fica como está."""
    with blocos._vez(plano):
        d = blocos._le(plano)
        l = [n for n, b in d["blocos"].items() if b["situacao"] == "falhou" and b.get("classe") and b.get("motivo") != "sem feição" and _quer(d["blocos"], n, so)]
        for n in l:
            d["blocos"][n]["situacao"] = "rural" if d["blocos"][n]["classe"] == "rural" else "urbano"
        if l:
            blocos._grava(plano, d)


def _situa(plano, nome, situacao, **mais):
    with blocos._vez(plano):
        d = blocos._le(plano)
        d["blocos"][nome].update(situacao=situacao, fim=time.strftime("%Y-%m-%d %H:%M:%S"), **mais)
        blocos._grava(plano, d)


def rodar(plano, so=None, modelo="sonnet", teto=15.0, por_pergunta=1.5):
    d = blocos._le(plano)
    if "metodo" not in d:
        print("Chame antes: rural.py classificar --plano <pasta>")
        return 1
    if not d.get("imagem"):
        print("O plano não tem a imagem. Crie com: blocos criar ... --imagem mosaico.tif")
        return 1
    if not _claude()[0]:
        print("Comando claude não encontrado. Sem ele, o agente faz os blocos pelas etapas do SKILL.md.")
        return 1
    blocos._qgis()
    so, motivo, seguidos, gasto, feitos, ruins, vivos, t0 = set(so or ()), None, 0, 0.0, 0, [], {}, time.time()
    if d["metodo"] == "padrao":
        _refaz(plano, so)
    print(f"{_reserva_conta(plano, so)} blocos a fazer, até {d['simultaneos']} ao mesmo tempo, nunca vizinhos.", flush=True)
    with concurrent.futures.ThreadPoolExecutor(12) as ex:
        while True:
            n = None
            if not motivo:
                n, d, falta = _reserva(plano, so)
                if n:
                    vivos[ex.submit((Bloco if d["blocos"][n]["classe"] == "rural" else Urbano)(plano, n, d, modelo, por_pergunta).fazer)] = n
                    continue
                if not falta and not vivos:
                    break
            if not vivos and motivo:
                break
            for f in concurrent.futures.wait(vivos, timeout=5, return_when=concurrent.futures.FIRST_COMPLETED)[0]:
                n = vivos.pop(f)
                try:
                    r = f.result()
                    _situa(plano, n, "pronto", feicoes=r["vias"])
                    feitos, seguidos, gasto = feitos + 1, 0, gasto + r["usd"]
                    print(f"[{feitos}] {n}: {r['vias']} vias, {r['km']} km, {r['tokens']} tokens, US$ {r['usd']:.2f}, {r['min']} min" + (f", pendências: {r['pendencias']}" if r["pendencias"] else "") + f" | total US$ {gasto:.2f}", flush=True)
                except Exception as x:
                    with_uso = os.path.join(plano, n, "uso.json")
                    if os.path.exists(with_uso):
                        with open(with_uso, encoding="utf-8") as h:
                            gasto += json.load(h).get("usd", 0)
                    if str(x) == "sem feição":
                        _situa(plano, n, "falhou", motivo="sem feição")
                        print(f"{n}: sem nenhuma via", flush=True)
                        continue
                    volta = isinstance(x, (Pare, Depois))
                    _situa(plano, n, ("rural" if d["blocos"][n]["classe"] == "rural" else "urbano") if volta else "falhou", **({} if volta else dict(motivo=str(x)[:200])))
                    sem_vaga = isinstance(x, Depois) and str(x).startswith("memória")
                    seguidos += not sem_vaga               # falta de memória é espera, não erro
                    ruins += [] if sem_vaga else [n]
                    print(("ESPERA " if sem_vaga else "ERRO ") + f"{n}: {x}" + (" (volta para a fila)" if volta else ""), flush=True)
                    if isinstance(x, Pare):
                        motivo = str(x)
                    elif seguidos >= 3:
                        motivo = "3 erros seguidos: limite de uso ou problema geral"
                    elif isinstance(x, Depois):
                        time.sleep(10)
                if gasto >= teto and not motivo:
                    motivo = f"teto de US$ {teto:.2f} atingido (--teto muda)"
    print(f"Fim em {(time.time() - t0) / 60:.0f} min: {feitos} prontos, {len(ruins)} com erro.")
    if motivo:
        print("PAROU:", motivo)
    if ruins or motivo:
        print("Repita o comando para continuar; os prontos não se refazem. Os que falharam entram de novo.")
    resumo(plano)
    return 1 if motivo else 0


def _reserva_conta(plano, so):
    B = blocos._le(plano)["blocos"]
    return sum(b["situacao"] in FILA and _quer(B, n, so) for n, b in B.items())


def resumo(plano):
    d, L, S = blocos._le(plano), ["| Bloco | Método | Vias | km | Dúvidas | Tokens | US$ | min |", "|---|---|---|---|---|---|---|---|"], {}
    for n in d["ordem"]:
        a = next((x for x in (os.path.join(plano, n, y) for y in ("resultado.json", "rural.json")) if os.path.exists(x)), "")   # rural.json: até a 0.5.3
        if d["blocos"][n]["situacao"] != "pronto" or not a:
            continue
        with open(a, encoding="utf-8") as f:
            r = json.load(f)
        m = r.get("metodo", "rural")
        S[m] = [x + y for x, y in zip(S.get(m, [0] * 5), (1, r["vias"], r["km"], r["tokens"], r["usd"]))]
        L.append(f"| {n} | {m} | {r['vias']} | {r['km']} | {r['duvidas']} | {r['tokens']} | {r['usd']:.3f} | {r['min']} |")
    for m, x in sorted(S.items()):
        L += [f"| Total {m} ({x[0]}) | | {x[1]} | {x[2]:.1f} | | {x[3]} | {x[4]:.2f} | |", f"| Por bloco {m} | | {x[1] / x[0]:.0f} | {x[2] / x[0]:.1f} | | {x[3] / x[0]:.0f} | {x[4] / x[0]:.3f} | |"]
    if S:
        with open(os.path.join(plano, "padrao.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(L) + "\n")
    print("\n".join(L[-2 * len(S):]) if len(L) > 45 else "\n".join(L))
    print(f"Tabela: {os.path.join(plano, 'padrao.md')}")
    return 0


def main():
    for f in (sys.stdout, sys.stderr):
        if hasattr(f, "reconfigure"):
            f.reconfigure(encoding="utf-8", errors="replace")
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("acao", choices=["classificar", "rodar", "resumo"])
    a.add_argument("--plano", required=True)
    a.add_argument("--metodo", choices=["padrao", "completo"], default="padrao")
    a.add_argument("--so")
    a.add_argument("--modelo", default="sonnet")
    a.add_argument("--teto", type=float, default=15.0)
    o = a.parse_args()
    plano = os.path.abspath(o.plano)
    if o.acao == "resumo":
        return resumo(plano)
    try:
        import qgis.core  # noqa: F401
    except ImportError:
        import sem_janela
        py = sem_janela.achar_python()
        if not py:
            print("Não achei o Python do QGIS. Defina QGIS_PYTHON com o caminho do python-qgis.bat (pasta bin do QGIS).")
            return 1
        return subprocess.run([py, os.path.abspath(__file__)] + sys.argv[1:], env=dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")).returncode
    if o.acao == "classificar":
        r = classificar(plano, o.metodo)
    else:
        r = rodar(plano, [x.strip() for x in (o.so or "").split(",") if x.strip()], o.modelo, o.teto)
    sys.stdout.flush()
    os._exit(r or 0)                                       # o fim do QGIS sem janela às vezes trava


if __name__ == "__main__":
    sys.exit(main())
