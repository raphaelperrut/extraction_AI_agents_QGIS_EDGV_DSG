# -*- coding: utf-8 -*-
"""Operações que o agente chama no QGIS. Toda função devolve um dicionário curto."""
import collections
import json
import math
import os
import re
import uuid

import numpy as np
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsEditorWidgetSetup, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature,
    QgsFeatureRequest, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes, NULL)
from qgis.PyQt.QtCore import QMetaType, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPainterPath

from . import faces as G
from . import imagem as V
from .base import FONTES, GEO, NOME_FONTE, caixa_texto, eh_osm, leia, limpo
from .comum import NOMES, TIPO, Comum, dec, r1
from .rotinas import Rotinas
from .faces import comprimento, contorno, dentro, linha, partes_area, partes_linha, poligono, ponto, ponto_em, recorta, vertices
from .contrato import Contrato

SIM, NAO = 1, 2


ATRIB = tuple(p + c for c in ("precario", "nome") for p in ("", "fonte_", "tipo_"))


def k_dentro(pontos, g):
    return any(g.contains(ponto(p)) for p in pontos)


class Edificada(Contrato, Rotinas, Comum):
    """Uma tarefa: uma área, uma imagem e um banco. O estado fica na pasta de trabalho.

    Face é cada pedaço do terreno fechado por via, ferrovia, hidrografia, delimitador ou moldura. O agente diz quais faces são
    área edificada; o programa põe um centroide em cada uma e confere se ficou furo.
    """
    GUARDA = ("delim",)

    def _onde(self, k):
        if isinstance(k, int) or str(k).isdigit():
            f = self._faces().get(int(k))
            return f and dentro(f["g"])
        return super()._onde(k)

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = leia("parametros.json"), leia("modelo_edificada.json")
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, destino={}, modelo="2.0", vistas={}, registro=[], delim={}, prox=1, decisoes=[], faces={}, prox_face=1,
                        excluidos=[], furos_aceitos=[], justificados=[], gravadas={}, exclui_ids={}, camadas_limite=None, por_quadra=False, imagens=[], fontes=[], divergencias=[], rotinas=None)
        if os.path.exists(self._arq("estado.json")):
            with open(self._arq("estado.json"), encoding="utf-8") as f:
                self.est.update(json.load(f))
            self.escala = escala or self.est.get("escala", self.escala)
        self._lim = self._fa = None

    # ============================================================== estado
    TRABALHO = ("delim", "prox", "decisoes", "faces", "prox_face", "excluidos", "furos_aceitos", "justificados", "fontes", "divergencias")

    def _guardar(self, acao=None, **dados):
        if acao:
            self._registra(acao, dados)
        self._fa = None
        self._grava_estado()
        self._mostra()

    def _antes(self):
        """Guarda o trabalho para desfazer(). Chame antes de mudar."""
        d = self._arq("desfazer")
        os.makedirs(d, exist_ok=True)
        fila = sorted(os.listdir(d))
        for v in fila[:-14]:
            os.remove(os.path.join(d, v))
        with open(os.path.join(d, f"{int(fila[-1][:6]) + 1 if fila else 1:06d}.json"), "w", encoding="utf-8") as f:
            json.dump({k: self.est[k] for k in self.TRABALHO}, f, ensure_ascii=False)

    def desfazer(self):
        """Volta um passo."""
        d = self._arq("desfazer")
        fila = sorted(os.listdir(d)) if os.path.isdir(d) else []
        if not fila:
            return dict(erro="Nada para desfazer.")
        with open(os.path.join(d, fila[-1]), encoding="utf-8") as f:
            self.est.update(json.load(f))
        os.remove(os.path.join(d, fila[-1]))
        self._guardar("desfazer")
        return dict(delimitadores=len(self.est["delim"]), decisoes=len(self.est["decisoes"]), restam=len(fila) - 1)

    @property
    def modelo(self):
        return self.modelos[self.est["modelo"]]

    # ============================================================= preparo
    def criar_banco(self, caminho, modelo="2.0"):
        """Cria um GeoPackage de teste com as camadas da subfase, moldura e revisão, na EDGV Topo, e carrega no projeto."""
        if os.path.exists(caminho):
            return dict(erro="O arquivo já existe; use definir() com as camadas dele ou outro nome.", caminho=caminho)
        m, txt = self.modelos[modelo], "varchar(255)"
        ident = [("id", txt)] + ([("geocodigo", txt)] if modelo == "2.0" else [])
        W = dict(p=QgsWkbTypes.Type.MultiPoint, l=QgsWkbTypes.Type.MultiLineString, a=QgsWkbTypes.Type.MultiPolygon)
        planos = [(n, W[c["geom"]], ident + [(a["nome"], a["tipo"]) for a in c["atributos"]] + [("observacao", txt)]) for n, c in m["camadas"].items()]
        planos.append(("aux_moldura_a", W["a"], ident + [("nome", txt), ("mi", txt), ("inom", txt), ("observacao", txt)]))
        planos += [(f"aux_revisao_{s}", W[s], ident + [("descricao", txt), ("subfase_id", "integer"), ("corrigido", "smallint"), ("justificativa", txt), ("observacao", txt)]) for s in "pla"]
        for i, (nome, geom, cs) in enumerate(planos):
            fs = QgsFields()
            for n, t in cs:
                c = QgsField(n, TIPO[t.split("(")[0]])
                if t.startswith("varchar"):
                    c.setLength(255)
                fs.append(c)
            o = QgsVectorFileWriter.SaveVectorOptions()
            o.driverName, o.layerName, o.fileEncoding, o.layerOptions = "GPKG", nome, "UTF-8", ["GEOMETRY_NAME=geom", "FID=fid"]
            if i:
                o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
            w = QgsVectorFileWriter.create(caminho, fs, geom, QgsCoordinateReferenceSystem(GEO), QgsProject.instance().transformContext(), o)
            if w.hasError() != QgsVectorFileWriter.WriterError.NoError:
                raise RuntimeError(w.errorMessage())
            del w
        self.est["modelo"] = modelo
        for nome, _, _ in planos:
            c = QgsVectorLayer(f"{caminho}|layername={nome}", nome, "ogr")
            d = m["camadas"].get(nome)
            if d and d["atributos"]:
                for a in d["atributos"]:
                    if a.get("valores"):
                        c.setEditorWidgetSetup(c.fields().indexOf(a["nome"]), QgsEditorWidgetSetup("ValueMap", {"map": [{f"{n} ({k})": k} for k, n in a["valores"].items()]}))
                c.saveStyleToDatabase("dominios", "Nomes dos domínios da EDGV Topo na tabela", True, "")
            QgsProject.instance().addMapLayer(c)
            if d:
                self.est["destino"][nome] = c.id()
        self._guardar("criar_banco", caminho=caminho, modelo=f'{m["modelo"]} {m["versao"]}')
        return dict(caminho=caminho, modelo=f'{m["modelo"]} {m["versao"]}', camadas=[p[0] for p in planos])

    @staticmethod
    def _fonte(c):
        if c.providerType() == "ogr":
            return c.source().split("|")[0]
        return re.sub(r"\s*(table|key|estimatedmetadata|srid|type|checkPrimaryKeyUnicity|sql)=.*", "", c.source())

    def definir(self, imagem=None, area=None, banco=None, linhas=None, teste=False):
        """Diz com que imagem, área, banco e linhas trabalhar.

        imagem: nome ou id da camada, arquivo local ou WMS aberto no projeto. teste: só com True aceita imagem que não é de produção.
        area: [xmin, ymin, xmax, ymax] em graus, camada de moldura (usa a seleção) ou "tela".
        banco: camada delimitador_area_edificada_l do banco de destino; o centroide e o polígono são achados pelo nome.
        linhas: nomes das camadas que fecham os polígonos, se não forem as da EDGV Topo já abertas no projeto. Exemplo: {"R": ["minhas_vias"]}.
        """
        if imagem and (r := self._usa_imagem(self._camada(imagem), teste)):
            return r
        if area is not None and not self._le_area(area):
            return dict(erro="Área vazia.")
        if linhas is not None:
            self.est["camadas_limite"] = linhas
        if banco:
            ref = self._camada(banco)
            dest = {n: next((c.id() for c in QgsProject.instance().mapLayersByName(n) if self._fonte(c) == self._fonte(ref)), None) for n in self.modelos["2.0"]["camadas"]}
            for n in [n for n, i in dest.items() if not i and ref.providerType() == "ogr"]:  # as outras do mesmo arquivo entram sozinhas
                c = QgsVectorLayer(f"{self._fonte(ref)}|layername={n}", n, "ogr")
                if c.isValid():
                    QgsProject.instance().addMapLayer(c)
                    dest[n] = c.id()
            dest = {n: i for n, i in dest.items() if i}
            falta = {"delimitador_area_edificada_l", "centroide_area_edificada_p"} - set(dest)
            if falta:
                return dict(erro=f"Abra no projeto, do mesmo banco: {', '.join(sorted(falta))}.")
            self.est.update(destino=dest, modelo="1.4" if "nome" in self._camada(dest["centroide_area_edificada_p"]).fields().names() else "2.0")
        self._lim = None
        try:
            for x in "RFHO":
                self._camadas_de(x)
        except ValueError as x:
            return dict(erro=str(x))
        self._guardar("definir", imagem=imagem, banco=banco)
        return self.situacao()

    def situacao(self):
        """Onde a tarefa está e o que falta."""
        d = dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, sistema=self.est["crs"], imagem=self.est["imagem"], camadas_destino=len(self.est["destino"]),
                 delimitadores=len(self.est["delim"]), km_delimitador=round(sum(comprimento(x["pts"]) for x in self.est["delim"].values()) / 1000, 2))
        if self._em_teste():
            d["aviso"] = "Imagem só de teste: o resultado não é produto."
        if self.est["area"]:
            j, f = self.janelas(), self._faces()
            d.update(faces=len(f), edificadas=sum(x["v"] is True for x in f.values()), nao_edificadas=sum(x["v"] is False for x in f.values()), agua_ou_sem_dados=sum(x["v"] == "mascara" for x in f.values()),
                     por_decidir=sum(x["v"] is None for x in f.values()), furos_a_resolver=sum(x["situacao"] != "aceito" for x in self._furos()), janelas=j["total"], janelas_por_ver=j["por_ver"])
        return d

    # ======================================================== linhas e faces
    def linhas(self):
        """O que há para fechar os polígonos: camadas usadas, quilômetros e pontas soltas que ficam perto de outra linha."""
        l = self._limites()
        km = collections.Counter()
        for letra, p in l:
            km[NOMES[letra]] += comprimento(p) / 1000
        falta = [n for x in "RFH" for n in self.par["linhas"][x][:1] if not self._camadas_de(x)]
        return dict(camadas=sorted({c.name() for x in "RFHO" for c in self._camadas_de(x)}), km={k: round(v, 2) for k, v in km.items()}, mascaras=len(self._masc), curvas_de_nivel_ignoradas=self._curvas()[0],
                    camadas_que_faltam=falta, quase_ligadas=self._quase()[:20],
                    aviso="Sem estas camadas a área edificada fica com delimitador onde já há limite natural. Extraia-as antes." if falta else None)

    def _faces(self):
        """{id: dict(g, v, ...)}. v: True edificada, False não, None por decidir, 'mascara' água ou área sem dados."""
        if self._fa is not None:
            return self._fa
        gs = G.monta([p for _, p in self._limites()] + [x["pts"] for x in self.est["delim"].values()], self._area())
        velhas = {int(k): v for k, v in self.est["faces"].items()}
        ind, ids, usados = G.indice(gs), {}, set()

        def onde(p):
            q = ponto(p)
            return next((i for i in ind.intersects(q.boundingBox()) if gs[i].contains(q)), None)
        for k in sorted(velhas):  # a face guarda o número enquanto contiver o mesmo ponto interior
            i = onde(velhas[k])
            if i is not None and i not in ids:
                ids[i] = k
                usados.add(k)
        out = {}
        for i, g in enumerate(gs):
            if i not in ids:
                ids[i] = self.est["prox_face"]
                self.est["prox_face"] += 1
            out[ids[i]] = dict(g=g, v=None, m2=g.area())
        self.est["faces"] = {k: r1(dentro(x["g"])) if k not in usados else velhas[k] for k, x in out.items()}
        for k, x in out.items():
            c = x["g"].pointOnSurface()
            if any(m.contains(c) for m in self._masc):
                x["v"] = "mascara"
        por = collections.defaultdict(list)
        for d in self.est["decisoes"]:
            i = onde(d["p"])
            if i is not None:
                por[ids[i]].append(d)
        for k, l in por.items():
            if out[k]["v"] == "mascara":
                continue
            if len({(d["v"], d.get("precario")) for d in l}) == 1:
                out[k].update(l[-1])
            else:
                out[k]["conflito"] = True
        self._fa = out
        return out

    def _decide(self, ids, v, **extra):
        f = self._faces()
        ids = [ids] if isinstance(ids, int) else list(ids)
        ruim = [i for i in ids if i not in f or f[i]["v"] == "mascara"]
        if ruim:
            return dict(erro="Face inexistente, ou de água: veja os números em ver().", faces=ruim)
        alvo = [f[i]["g"] for i in ids]
        self.est["decisoes"] = [d for d in self.est["decisoes"] if not any(g.contains(ponto(d["p"])) for g in alvo)]
        for i, g in zip(ids, alvo):
            self.est["decisoes"].append(dict(p=list(dentro(g)), v=v, **(dict({c: f[i].get(c) for c in ATRIB}, precario=f[i].get("precario") or NAO) if v else dict(precario=None)), **extra))
        return dict(faces=len(ids))

    def _atribui(self, valores, campo, fonte, tipo, ausencia=False):
        """valores: {face: valor}. Grava o atributo se a fonte vale mais que a que já estava ou empata com ela; o que discorda vai para as divergências."""
        fs, mudou, difere = self._faces(), [], []
        for d in self.est["decisoes"]:
            k = next((k for k in valores if fs[k]["g"].contains(ponto(d["p"]))), None)
            if k is None or d["v"] is not True:
                continue
            novo, velho, antes = valores[k], d.get(campo), d.get("tipo_" + campo)
            if antes is None and velho not in (None, NAO):
                antes = "carta"                                  # veio do banco, sem dizer de onde: dado não oficial não troca
            if ausencia and antes is None:
                continue                                         # a fonte não traz nada aqui e o valor é o inicial: segue como está
            vale = antes is None or FONTES[tipo] <= FONTES[antes]
            if antes and novo != velho:
                x = dict(p=r1(d["p"]), campo=campo, fica=novo if vale else velho, fonte=fonte if vale else d.get("fonte_" + campo) or "banco", outro=velho if vale else novo,
                         outra_fonte=(d.get("fonte_" + campo) or "banco") if vale else fonte)
                if x not in self.est["divergencias"]:
                    self.est["divergencias"].append(x)
                difere.append(dict(face=k, **x))
            if vale:
                d.update({campo: novo, "fonte_" + campo: f"{fonte} ({NOME_FONTE[tipo]})", "tipo_" + campo: tipo})
                mudou.append(k)
        return mudou, difere

    def edificada(self, ids, precario=None, motivo="vista na imagem", fonte=None, nome=None, tipo=None):
        """Marca faces como área edificada.

        precario (1 Sim, 2 Não) e nome pedem fonte e tipo: "operador", "oficial" (IBGE, prefeitura), "carta" (carta antiga do Exército) ou "nao_oficial" (OpenStreetMap e outros).
        Fonte de tipo mais fraco não troca valor de fonte mais forte: a divergência volta no retorno e vai para o relatório.
        """
        if (precario or nome) and (tipo not in FONTES or not fonte):
            return dict(erro="Atributo pede fonte: fonte=\"IBGE 2022\", tipo=\"operador\", \"oficial\", \"carta\" ou \"nao_oficial\".")
        self._antes()
        r = self._decide(ids, True, motivo=motivo, fonte="imagem")
        if "erro" not in r:
            self._fa, dif = None, []
            for campo, valor in (("precario", precario and int(precario)), ("nome", nome)):
                if valor:
                    dif += self._atribui({i: valor for i in ([ids] if isinstance(ids, int) else ids)}, campo, fonte, tipo)[1]
            if dif:
                r["divergencias"] = dif
            self._guardar("edificada", faces=ids, motivo=motivo)
            r["furos_a_resolver"] = [x["centro"] for x in self._furos() if x["situacao"] != "aceito"][:10]
        return r

    def nao_edificada(self, ids, motivo):
        """Marca faces como não edificadas. O motivo vai para o relatório."""
        if not motivo:
            return dict(erro="Diga o motivo.")
        self._antes()
        r = self._decide(ids, False, motivo=motivo, fonte="imagem")
        if "erro" not in r:
            self._guardar("nao_edificada", faces=ids, motivo=motivo)
        return r

    def _parte_edificada(self):
        """{face: parte da área com indício de edificação}."""
        m, x0, y1 = self._mancha_imagem()
        fs = self._faces()
        c = self._carimba(fs, m.shape, x0, y1)
        n = max(fs, default=0) + 1
        tot, sim = np.bincount(c.ravel(), minlength=n), np.bincount(c.ravel(), weights=m.ravel(), minlength=n)
        out = {}
        for k, x in fs.items():
            if tot[k]:
                out[k] = float(sim[k] / tot[k])
            else:
                p = dentro(x["g"])
                out[k] = float(m[min(m.shape[0] - 1, max(0, int((y1 - p[1]) / V.CELULA))), min(m.shape[1] - 1, max(0, int((p[0] - x0) / V.CELULA)))])
        return out

    def sugerir(self, refazer=False):
        """Decide pela imagem as faces claras: quadra cheia de casas e campo, mata ou lavoura sem nada. O resto fica para você olhar.

        refazer=True joga fora o que o próprio programa decidiu antes; o que você decidiu fica.
        """
        self._antes()
        if refazer:
            self.est["decisoes"] = [d for d in self.est["decisoes"] if d.get("fonte") != "indicio"]
            self._fa = None
        sim, nao, duv, parte = [], [], [], self._parte_edificada()
        alto, baixo, minimo = self.par["quadra_edificada"]["valor"], self.par["quadra_vazia"]["valor"], self.minimo("area_min_mm2")
        for k, x in self._faces().items():
            if x["v"] is not None:
                continue
            p = parte[k]
            if p >= alto:
                sim.append(k)
            elif p <= baixo and p * x["m2"] < minimo / 2:
                nao.append(k)
            else:
                duv.append(k)
        if sim:
            self._decide(sim, True, motivo="telhados em mais de 60% da face", fonte="indicio")
        if nao:
            self._decide(nao, False, motivo="sem indício de construção na imagem", fonte="indicio")
        self._guardar("sugerir", edificadas=len(sim), nao_edificadas=len(nao), por_decidir=len(duv))
        f = self._faces()
        return dict(edificadas=len(sim), nao_edificadas=len(nao), por_decidir=[dict(id=k, ha=round(f[k]["m2"] / 1e4, 1), parte_edificada=round(parte[k], 2),
                    acao="delimitar" if f[k]["m2"] * parte[k] >= minimo and f[k]["m2"] > 4 * minimo else "olhar") for k in sorted(duv, key=lambda k: -f[k]["m2"])],
                    proximo="propor_delimitadores(); ver_faces(); depois ver() janela por janela, também nas faces decididas pelo programa")

    # ======================================================= delimitadores
    def _prende(self, p, sem=None, tol=None):
        """Leva a ponta para a linha vizinha: vértice existente se houver um perto, senão o ponto da linha. Devolve (ponto, em que tocou, distância)."""
        tol = tol or self.par["prender_m"]["valor"]
        g = ponto(p)
        self._limites()
        cand = [(self._lim[i][1], NOMES[self._lim[i][0]]) for i in self._ilim.intersects(g.buffer(tol, 6).boundingBox())]
        cand += [(x["pts"], f"delimitador {k}") for k, x in self.est["delim"].items() if k != str(sem)]
        cand += [(q, "moldura") for q in partes_linha(self._borda_g)]
        melhor = None
        for pts, nome in cand:
            d = linha(pts).distance(g)
            if d <= tol and (melhor is None or d < melhor[0]):
                melhor = (d, pts, nome)
        if melhor is None:
            return tuple(p), None, None
        d, pts, nome = melhor
        v = min(pts, key=lambda q: math.dist(p, q))
        if nome != "moldura" and math.dist(p, v) <= d + self.par["vertice_m"]["valor"] and self._borda(v) > -1:
            return tuple(v), nome, d
        q = linha(pts).nearestPoint(g).asPoint()
        q = (q.x(), q.y())
        if nome.startswith("delimitador"):  # o outro delimitador é nosso: ganha o vértice já
            self._poe_vertice(nome.split()[1], q)
        return q, nome, d

    def _poe_vertice(self, k, q):
        pts = self.est["delim"][k]["pts"]
        i = min(range(len(pts) - 1), key=lambda i: linha(pts[i:i + 2]).distance(ponto(q)))
        if math.dist(pts[i], q) > 1e-6 and math.dist(pts[i + 1], q) > 1e-6:
            pts.insert(i + 1, list(q))

    def _novo(self, pts, origem, motivo):
        k = str(self.est["prox"])
        self.est["prox"] += 1
        fechado = math.dist(pts[0], pts[-1]) < self.par["prender_m"]["valor"] and len(pts) > 3
        if fechado and self._prende(pts[0])[1] is None:
            pts = list(pts[:-1]) + [pts[0]]
            toca = ["fechado em si mesmo"] * 2
        else:
            a, ta, _ = self._prende(pts[0], k)
            b, tb, _ = self._prende(pts[-1], k)
            pts, toca = [a] + list(pts[1:-1]) + [b], [ta, tb]
        # tira o vértice colado na ponta que foi puxada, para não sobrar um cotovelo
        while len(pts) > 3 and math.dist(pts[0], pts[1]) < 2:
            pts.pop(1)
        while len(pts) > 3 and math.dist(pts[-1], pts[-2]) < 2:
            pts.pop(-2)
        pts = self._corta_na_area(pts)
        if not pts:
            return None, None
        self.est["delim"][k] = dict(pts=[list(q) for q in pts], origem=origem, motivo=motivo)
        return k, toca

    def _corta_na_area(self, pts):
        g = linha(pts)
        if self._motor.contains(g.constGet()) or self._area().buffer(.01, 4).contains(g):
            return pts
        p = partes_linha(g.intersection(self._area()))
        return max(p, key=comprimento) if p else None

    def _ao_lado(self, k):
        """Faces dos dois lados de um delimitador, com a decisão e a parte edificada pela imagem."""
        g, f = linha(self.est["delim"][k]["pts"]), self._faces()
        parte = self._parte_edificada() if self.est.get("indicio") else {}
        return {i: dict(ha=round(x["m2"] / 1e4, 2), decisao={True: "edificada", False: "não edificada", None: "por decidir"}.get(x["v"], x["v"]),
                        **(dict(parte_edificada=round(parte[i], 2)) if parte else {})) for i, x in f.items() if x["g"].distance(g) < .01 and contorno(x["g"]).buffer(.05, 2).intersection(g).length() > 2}

    def delimitar(self, pontos, vista=None, motivo="limite da edificação visto na imagem"):
        """Novo delimitador. pontos: pixels da vista, ou metros se vista=None. As pontas vão sozinhas para a linha, a moldura ou o delimitador mais próximo."""
        p = [self._coord(q, vista) for q in pontos]
        if len(p) < 2:
            return dict(erro="São precisos ao menos dois pontos.")
        antes = {k: x["v"] for k, x in self._faces().items()}
        self._antes()
        k, toca = self._novo(p, "agente", motivo)
        if k is None:
            return dict(erro="A linha ficou fora da área.")
        self._reabre(k)
        self._guardar("delimitar", id=k)
        f = self._ao_lado(k)
        return dict(id=int(k), m=round(comprimento(self.est["delim"][k]["pts"])), pontas=toca, faces_ao_lado=f, faces_novas=[i for i in self._faces() if i not in antes],
                    aviso="Ponta solta: a linha não chegou a nada. Refaça com o ponto final mais perto da via, do rio ou da moldura." if None in toca else
                    "Não dividiu nenhuma face." if len(f) < 2 else None, proximo="edificada(ids) e nao_edificada(ids, motivo) nas faces por decidir")

    def _reabre(self, k):
        """As faces cortadas por um delimitador novo voltam a ficar por decidir."""
        self._fa = None
        g = linha(self.est["delim"][k]["pts"])
        alvo = [x["g"] for x in self._faces().values() if x["g"].distance(g) < .01 and contorno(x["g"]).buffer(.05, 2).intersection(g).length() > 2]
        self.est["decisoes"] = [d for d in self.est["decisoes"] if not any(a.contains(ponto(d["p"])) for a in alvo)]
        self._fa = None

    def corrigir(self, id, pontos, vista=None):
        """Troca o trecho do delimitador entre o primeiro e o último ponto dados; o resto fica. Ponto perto da ponta troca a ponta também."""
        k = self._num(id)[0]
        if k not in self.est["delim"]:
            return dict(erro="Delimitador inexistente.")
        p = [self._coord(q, vista) for q in pontos]
        old = [tuple(q) for q in self.est["delim"][k]["pts"]]
        L = comprimento(old)
        s = [linha(old).lineLocatePoint(ponto(q)) for q in (p[0], p[-1])]
        if s[0] > s[1]:
            p, s = p[::-1], s[::-1]
        ini = [q for q in old if linha(old).lineLocatePoint(ponto(q)) < s[0] - 1] if s[0] > 15 else []
        fim = [q for q in old if linha(old).lineLocatePoint(ponto(q)) > s[1] + 1] if s[1] < L - 15 else []
        dec_ = {i: (x["v"], x.get("motivo"), x.get("precario")) for i, x in self._faces().items()}
        self._antes()
        velho = self.est["delim"].pop(k)
        novo, toca = self._novo(ini + p + fim, "agente", velho["motivo"])
        if novo is None:
            self.desfazer()
            return dict(erro="A linha ficou fora da área.")
        self.est["delim"][k] = self.est["delim"].pop(novo)
        self._guardar("corrigir", id=k)
        mud = [i for i, x in self._faces().items() if i in dec_ and x["v"] != dec_[i][0]]
        return dict(id=int(k), m=round(comprimento(self.est["delim"][k]["pts"])), pontas=toca, faces_ao_lado=self._ao_lado(k), decisao_mudou=mud)

    @staticmethod
    def _num(ids):
        """Aceita 4, "4", "L4" ou uma lista deles."""
        return [str(i).strip().lstrip("Ll") for i in ([ids] if isinstance(ids, (int, str)) else ids or [])]

    def excluir(self, ids, motivo):
        """Retira delimitadores. As faces que se juntam com decisões diferentes voltam a ficar por decidir."""
        ids = self._num(ids)
        falta = [k for k in ids if k not in self.est["delim"]]
        if falta or not motivo:
            return dict(erro=f"Delimitador inexistente: {', '.join(falta)}." if falta else "Diga o motivo.", delimitadores=list(self.est["delim"]))
        self._antes()
        for k in ids:
            if k in self.est["delim"]:  # se os dois lados não tinham a mesma decisão, a face juntada volta a ficar por decidir
                g, fs = linha(self.est["delim"][k]["pts"]), self._faces().values()
                viz = [y for y in fs if y["g"].distance(g) < .01 and contorno(y["g"]).buffer(.05, 2).intersection(g).length() > 2]
                if len({y["v"] for y in viz}) > 1:
                    self.est["decisoes"] = [d for d in self.est["decisoes"] if not any(y["g"].contains(ponto(d["p"])) for y in viz)]
                self._fa = None
            x = self.est["delim"].pop(k, None)
            if x:
                self.est["excluidos"].append(dict(id=int(k), motivo=motivo, m=round(comprimento(x["pts"])), centro=r1(ponto_em(x["pts"], comprimento(x["pts"]) / 2)[0])))
        self._guardar("excluir", ids=ids, motivo=motivo)
        f = self._faces()
        return dict(restam=len(self.est["delim"]), por_decidir=[k for k, x in f.items() if x["v"] is None])

    def propor_delimitadores(self, ids=None):
        """Desenha, nas faces que só em parte têm construção, a linha que separa o conjunto edificado do resto. É proposta: olhe e corrija cada uma."""
        m, x0, y1 = self._mancha_imagem()
        f, parte, minimo = self._faces(), self._parte_edificada(), self.minimo("area_min_mm2")
        ids = [ids] if isinstance(ids, int) else ids or [k for k, x in f.items() if x["v"] is None and x["m2"] > 2 * minimo and parte[k] * x["m2"] > minimo / 2]
        c, feitas, sem = self._carimba(f, m.shape, x0, y1), [], []
        self._antes()
        geo = (x0, V.CELULA, 0, y1, 0, -V.CELULA)
        for k in ids:
            face, borda = f[k]["g"], contorno(f[k]["g"])
            ps = [poligono(a) for a in V.poligonos(m & (c == k), geo, minimo / 4)]
            ps = [p for p in ps if p.area() > minimo / 4]
            if not ps:
                sem.append(k)
                continue
            fora = face.buffer(60, 4).difference(face)
            u = G.une([p.buffer(3, 4) for p in ps]).simplify(6)
            r = 1.5 * self.minimo("juntar_mm") / 2
            u = G.une([u, fora]).buffer(r, 6).buffer(-r, 6).intersection(face)       # encosta na via o que ficou a poucos metros dela
            u = u.buffer(-8, 4).buffer(8, 4).intersection(face)                       # tira a tira fina ao longo da via onde não há casa
            nucleo = G.une(ps)
            u = G.une([poligono([a for i, a in enumerate(p) if i == 0 or poligono([a]).area() > minimo]) for p in partes_area(u) if poligono(p).intersection(nucleo).area() > 200])
            # recorte sem construção menor que o mínimo da norma não vira vazio: entra na mancha
            u = G.une_faces([u] + [q for q in (poligono(p) for p in partes_area(face.difference(u))) if q.area() < minimo]) if not u.isEmpty() else u
            if u.isEmpty() or u.area() > .97 * face.area():
                sem.append(k)
                continue
            corte = contorno(u).difference(borda.buffer(2, 4))
            for p in partes_linha(corte.mergeLines() if corte.isMultipart() else corte):
                p = partes_linha(linha(p).simplify(5))[0]
                if comprimento(p) < 12:
                    continue
                n, toca = self._novo(p, "proposta", "separa o conjunto edificado do terreno sem construção")
                if n:
                    feitas.append(dict(id=int(n), face=k, m=round(comprimento(self.est["delim"][n]["pts"])), pontas=toca))
        for x in feitas:
            self._reabre(str(x["id"]))
        self._guardar("propor_delimitadores", faces=ids, feitas=len(feitas))
        s = self.sugerir()
        return dict(propostas=feitas, sem_proposta=sem, faces_por_decidir=s.get("por_decidir"), proximo="ver_delimitadores() e corrigir(), delimitar() ou excluir()")

    def limpar(self):
        """Retira o delimitador, ou o pedaço dele, que tem a mesma decisão dos dois lados: não separa nada e o DSGTools o acusa."""
        self._antes()
        tirados = []
        for k, fora in self._sem_uso(True):
            old = self.est["delim"].pop(k)
            tirados.append(int(k))
            s, L = 0.0, comprimento(old["pts"])
            for a, b in fora + [(L, L)]:  # guarda o que sobra entre os pedaços retirados, com as pontas exatas nos encontros
                q, s = recorta(old["pts"], s, a) if a - s > 1 else None, b
                if q:
                    n = str(self.est["prox"])
                    self.est["prox"] += 1
                    self.est["delim"][n] = dict(old, pts=[list(z) for z in q])
        self._guardar("limpar", ids=tirados)
        return dict(mexidos=tirados, restam=len(self.est["delim"]))

    def _nos_do_delim(self, k):
        """Pedaços do delimitador k entre os pontos em que outra linha o toca ou cruza."""
        pts = [tuple(q) for q in self.est["delim"][k]["pts"]]
        g = linha(pts)
        outras = [linha(self._lim[i][1]) for i in self._ilim.intersects(g.boundingBox().buffered(1))] + [linha(x["pts"]) for j, x in self.est["delim"].items() if j != k]
        s = {0.0, comprimento(pts)}
        for o in outras:
            if o.distance(g) < .01:
                for q in o.buffer(.01, 1).intersection(g).asGeometryCollection() if not o.intersects(g) else o.intersection(g).asGeometryCollection():
                    for v in vertices(q):
                        s.add(g.lineLocatePoint(ponto(v)))
        s = sorted(s)
        return pts, [(a, b) for a, b in zip(s, s[1:]) if b - a > .5]

    def _sem_uso(self, medidas=False):
        """[(id, [pedaços que não separam nada])]; com medidas=True, cada pedaço é (metro inicial, metro final)."""
        f, out = self._faces(), []
        l = list(f.values())
        ind = G.indice([x["g"] for x in l])

        def lado(p):
            q = ponto(p)
            x = next((l[i] for i in ind.intersects(q.boundingBox()) if l[i]["g"].contains(q)), None)
            return None if x is None else "por decidir" if x["v"] is None else (x["v"] is True, x.get("precario") if x["v"] is True else None)
        for k in self.est["delim"]:
            pts, trechos = self._nos_do_delim(k)
            ruim = []
            for a, b in trechos:
                p, an = ponto_em(pts, (a + b) / 2)
                d = [lado((p[0] + s * .4 * math.sin(an), p[1] - s * .4 * math.cos(an))) for s in (1, -1)]
                if d[0] == d[1] and d[0] != "por decidir":  # sem decisão ainda não se sabe se separa
                    ruim.append((a, b) if medidas else recorta(pts, a, b))
            if ruim:
                out.append((k, ruim))
        return out

    # ================================================== furos e centroides
    def _mancha(self):
        return G.une_faces([x["g"] for x in self._faces().values() if x["v"] is True])

    def _furos(self):
        """Vazios dentro da mancha: faces sem centroide cercadas de área edificada."""
        out, mask, minimo = [], G.une(self._masc) if self._lim is not None and self._masc else QgsGeometry(), self.minimo("furo_min_mm2")
        fs = self._faces()
        for h in G.furos(self._mancha()):
            seco = h if mask.isEmpty() else h.difference(mask)
            c = dentro(h)
            ids = [k for k, x in fs.items() if h.buffer(.05, 2).contains(x["g"].pointOnSurface()) and x["v"] is not True]
            ok = next((x for x in self.est["furos_aceitos"] if h.contains(ponto(x["p"]))), None)
            if seco.isEmpty() or seco.area() < 5:
                s = "aceito"
                ok = dict(motivo="massa d'água ou área sem dados")
            elif ok and h.area() >= minimo:
                s = "aceito"
            else:
                s = "preencher" if h.area() < minimo else "decidir"
            out.append(dict(centro=r1(c), m2=round(h.area()), faces=ids, situacao=s, motivo=(ok or {}).get("motivo"), g=h))
        return out

    def furos(self):
        """Lista os furos. 'preencher': menor que o mínimo da norma. 'decidir': olhe e preencha, ou aceite com motivo."""
        return [{k: v for k, v in x.items() if k != "g"} for x in self._furos()]

    def preencher_furos(self, so_pequenos=True):
        """Torna edificadas as faces dos furos menores que o mínimo (ou de todos, com so_pequenos=False)."""
        ids = [k for x in self._furos() if x["situacao"] == "preencher" or (not so_pequenos and x["situacao"] == "decidir") for k in x["faces"] if self._faces()[k]["v"] != "mascara"]
        if ids:
            self._antes()
            self._decide(ids, True, motivo="vazio dentro da mancha, menor que o mínimo" if so_pequenos else "vazio dentro da mancha", fonte="furo")
            self._guardar("preencher_furos", faces=ids)
        return dict(preenchidas=ids, restam=[x for x in self.furos() if x["situacao"] != "aceito"])

    def aceitar_furo(self, centro, motivo):
        """Mantém aberto um vazio grande (parque, lagoa, campo). centro: o ponto devolvido por furos()."""
        h = next((x for x in self._furos() if x["g"].contains(ponto(centro))), None)
        if h is None:
            return dict(erro="Não há furo nesse ponto.")
        if h["m2"] < self.minimo("furo_min_mm2"):
            return dict(erro=f"O furo tem {h['m2']} m², menos que o mínimo: preencha.")
        self._antes()
        self.est["furos_aceitos"].append(dict(p=list(centro), motivo=motivo))
        self._guardar("aceitar_furo", centro=centro, motivo=motivo)
        return dict(aceito=h["m2"])

    def _passagens(self):
        """[(geometria, faces, justificada)] dos trechos finos que ligam duas partes da mancha."""
        f, out = self._faces(), []
        for h in G.passagens(self._mancha(), self.minimo("passagem_mm"), self._borda_g):
            c = dentro(h)
            ks = {k: x["g"].intersection(h).area() for k, x in f.items() if x["v"] is True and x["g"].boundingBoxIntersects(h)}
            out.append(dict(g=h, centro=r1(c), faces=sorted((k for k, a in ks.items() if a > 20), key=lambda k: -ks[k]), aceita=any(h.distance(ponto(j["p"])) < 5 for j in self.est["justificados"])))
        return out

    def passagens(self):
        """Trechos finos (menos de 2 mm na carta) que ligam duas partes da área edificada. Se não têm construção, tire-os: cada lado fecha o seu polígono.

        ligadas: faces edificadas com pouca construção que continuam a passagem (pista, alça, canteiro) e costumam sair junto com ela.
        """
        f, parte, out = self._faces(), self._parte_edificada(), []
        poucas = {k for k, x in f.items() if x["v"] is True and parte[k] < self.par["quadra_edificada"]["valor"]}
        for x in self._passagens():
            if x["aceita"]:
                continue
            fila, vistas = list(x["faces"]), set(x["faces"])
            while fila:
                a = f[fila.pop()]["g"]
                for k in poucas - vistas:
                    if f[k]["g"].distance(a) < .01 and contorno(f[k]["g"]).buffer(.05, 2).intersection(contorno(a)).length() > 2:
                        vistas.add(k)
                        fila.append(k)
            out.append(dict(centro=x["centro"], m2=round(x["g"].area()), faces={k: dict(ha=round(f[k]["m2"] / 1e4, 2), parte_edificada=round(parte[k], 2)) for k in x["faces"]}, ligadas=sorted(vistas - set(x["faces"]))))
        return dict(passagens=out, proximo="ver(centro=..., lado=400); sem construção: nao_edificada(faces, motivo), com delimitar() antes se só parte da face sai; com construção: justificar(centro, motivo)" if out else None)

    def precario_da_fonte(self, camada, fonte, tipo):
        """Marca assentamento precário nas faces cobertas em mais da metade pelos polígonos de uma camada. A geometria dela não entra no banco.

        tipo: "oficial" (IBGE, prefeitura), "carta" (carta antiga do Exército) ou "nao_oficial". A ordem de chamada não importa: vale a fonte mais forte.
        Onde a fonte mais forte cobre a área e não traz assentamento, o Sim de uma mais fraca não vale; vira divergência, para o operador decidir.
        """
        if tipo not in FONTES or not fonte:
            return dict(erro="Diga a fonte e o tipo: \"oficial\", \"carta\" ou \"nao_oficial\".")
        if eh_osm(self._camada(camada)) and tipo != "nao_oficial":
            return dict(erro="A camada vem do OpenStreetMap: tipo=\"nao_oficial\".")
        parte = self._cobertura(camada, {k: x["g"] for k, x in self._faces().items() if x["v"] is True})
        if not parte:
            return dict(faces=[], aviso="A camada não tem polígonos perto da área: não diz nada sobre ela.")
        self._antes()
        sim, resto = {k: SIM for k, x in parte.items() if x > .5}, {k: NAO for k, x in parte.items() if x <= .5}
        fortes = [x for x in self.est["fontes"] if FONTES[x["tipo"]] < FONTES[tipo]]
        barra = {k: next((x for x in fortes if k_dentro(x["sem"], self._faces()[k]["g"])), None) for k in sim}
        dif = []
        for k, x in barra.items():
            if x and self._faces()[k].get("precario") != SIM:
                d = dict(p=r1(dentro(self._faces()[k]["g"])), campo="precario", fica=NAO, fonte=x["fonte"], outro=SIM, outra_fonte=fonte)
                if d not in self.est["divergencias"]:
                    self.est["divergencias"].append(d)
                dif.append(dict(face=k, **d))
                del sim[k]
        sem = [list(dentro(self._faces()[k]["g"])) for k in resto]
        ids, d1 = self._atribui(sim, "precario", fonte, tipo)
        # ausência só derruba o Sim de fonte mais fraca, nunca o de fonte de mesmo tipo
        fracas = {k: NAO for k in resto if FONTES[tipo] < FONTES.get(self._faces()[k].get("tipo_precario") or ("carta" if self._faces()[k].get("precario") == SIM else "operador"))}
        _, d2 = self._atribui(fracas, "precario", fonte, tipo, ausencia=True)
        self.est["fontes"] = [x for x in self.est["fontes"] if (x["fonte"], x["tipo"]) != (fonte, tipo)] + [dict(fonte=fonte, tipo=tipo, camada=self._camada(camada).name(), sem=sem)]
        self._guardar("precario_da_fonte", faces=ids, fonte=fonte, tipo=tipo)
        return dict(faces=ids, divergencias=dif + d1 + d2)

    # ================================================================ telas
    def _feicoes(self):
        l = [("", letra, "l", [p]) for letra, p in self._limites()]
        return l + [(f"L{k}", "L", "l", [x["pts"]]) for k, x in self.est["delim"].items()]

    CORES_FACE = {True: QColor(255, 60, 40, 70), None: QColor(255, 220, 0, 95), "mascara": QColor(0, 120, 255, 90)}

    def _pinta(self, im, centro, lado, px, ids=True, ox=0, oy=0, P=None):
        """Faces por baixo das linhas: vermelho edificada, amarelo por decidir, sem cor não edificada; roxo furo."""
        fim = P is None
        P = P or QPainter(im)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        P.save()
        P.setClipRect(QRectF(ox, oy, px, px))
        e, ret = px / lado, QgsRectangle(centro[0] - lado / 2, centro[1] - lado / 2, centro[0] + lado / 2, centro[1] + lado / 2)

        def tela(q):
            return QPointF(ox + (q[0] - centro[0] + lado / 2) * e, oy + (centro[1] + lado / 2 - q[1]) * e)

        def caminho(g):
            c = QPainterPath()
            for p in partes_area(g):
                for a in p:
                    c.moveTo(tela(a[0]))
                    for q in a[1:]:
                        c.lineTo(tela(q))
            return c
        rot, vis = [], {}
        for k, x in self._faces().items():
            if not x["g"].boundingBoxIntersects(ret):
                continue
            r = x["g"].intersection(QgsGeometry.fromRect(ret))
            if r.isEmpty() or r.area() < 1:
                continue
            vis[k] = x["v"]
            if x["v"] in self.CORES_FACE:
                P.fillPath(caminho(x["g"]), QBrush(self.CORES_FACE[x["v"]]))
            if math.sqrt(r.area()) * e > 26:
                rot.append((k, tela(dentro(max((poligono(p) for p in partes_area(r)), key=lambda g: g.area())))))
        for h in self._furos():
            if h["situacao"] != "aceito":
                P.fillPath(caminho(h["g"]), QBrush(QColor(170, 0, 255, 160), Qt.BrushStyle.BDiagPattern))
        if ids:
            P.setFont(QFont("Arial", 9))
            for k, q in rot:
                w = 7 * len(str(k)) + 6
                caixa_texto(P, q.x() - w / 2, q.y() - 7, w, 14, k, {True: "#ffb0a0", None: "#ffe600", False: "#d0d0d0"}.get(self._faces()[k]["v"], "#80c0ff"), 150)
        P.restore()
        if fim:
            P.end()
        return vis

    def ver(self, janela=None, centro=None, lado=None, vetor=True, ids=True, px=1200):
        """Imagem com faces e linhas. janela: código de janelas(); sem nada, a área inteira. Amarelo: via; branco: ferrovia; azul: água; rosa: delimitador (L e número)."""
        if janela:
            j = self.janelas()
            if janela not in j["centros"]:
                return dict(erro="Janela inexistente.", janelas=list(j["centros"]))
            centro, lado = j["centros"][janela], j["lado_m"] * 1.06
            self._abriu(janela)
        elif not centro:
            b = self._area().boundingBox()
            centro, lado = (b.center().x(), b.center().y()), lado or max(b.width(), b.height()) * 1.04
        lado = lado or 400
        im = self._render(centro[0], centro[1], lado, px, [self._imagem()])
        vis = self._pinta(im, centro, lado, px, ids) if vetor else {}
        nome = f"vista_{janela}" if janela else f"vista_{int(centro[0])}_{int(centro[1])}_{int(lado)}"
        png, _ = self._tela(im, self._feicoes() if vetor else [], centro, lado, px, nome, ids)
        return dict(arquivo=png, vista=nome, metros_por_pixel=round(lado / px, 3), edificadas=[k for k, v in vis.items() if v is True], por_decidir=[k for k, v in vis.items() if v is None],
                    nao_edificadas=[k for k, v in vis.items() if v is False])

    def _folha(self, itens, nome, pagina, colunas, linhas, px):
        """Folha de quadros: itens = [(rótulo, centro, lado)]. Cada quadro mostra a imagem limpa e, ao lado, com as linhas."""
        n = colunas * linhas
        parte = itens[(pagina - 1) * n:pagina * n]
        if not parte:
            return dict(erro="Página vazia.", paginas=math.ceil(len(itens) / n))
        im = QImage(colunas * px * 2, linhas * (px + 18), QImage.Format.Format_RGB32)
        im.fill(QColor("black"))
        P, base = QPainter(im), self._imagem()
        for i, (t, c, lado) in enumerate(parte):
            ox, oy = (i % colunas) * px * 2, (i // colunas) * (px + 18) + 18
            q = self._render(c[0], c[1], lado, px, [base])
            P.drawImage(ox, oy, q)
            P.drawImage(ox + px, oy, q)
            self._pinta(None, c, lado, px, True, ox + px, oy, P)
            self._desenha(P, self._feicoes(), c, lado, px, ox + px, oy, ids=False)
            P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
            caixa_texto(P, ox, oy - 18, px * 2 - 4, 18, t, "#ffe600", 255)
        P.end()
        arq = self._arq(f"{nome}_{pagina}.jpg")
        im.save(arq, "JPG", 88)
        return dict(arquivo=arq, quadros=[t for t, _, _ in parte], paginas=math.ceil(len(itens) / n))

    def ver_faces(self, ids=None, pagina=1, colunas=2, linhas=3, px=380):
        """Quadros ampliados das faces; sem ids, as que faltam decidir."""
        f = self._faces()
        ids = [ids] if isinstance(ids, int) else ids or [k for k, x in f.items() if x["v"] is None]
        parte = self._parte_edificada()
        it = []
        for k in ids:
            b = f[k]["g"].boundingBox()
            it.append((f'face {k}: {dec(f[k]["m2"] / 1e4, 2)} ha, indício {parte[k]:.0%}', (b.center().x(), b.center().y()), max(80, 1.25 * max(b.width(), b.height()))))
        return self._folha(it, "faces", pagina, colunas, linhas, px)

    def ver_delimitadores(self, ids=None, pagina=1, lado=260.0, colunas=2, linhas=3, px=380):
        """Percorre cada delimitador em quadros de `lado` metros. Olhe todos: a linha tem de passar entre a última casa e o terreno vazio."""
        it = []
        for k in self._num(ids) or list(self.est["delim"]):
            p = self.est["delim"][k]["pts"]
            L = comprimento(p)
            n = max(1, math.ceil(L / (lado * .8)))
            for i in range(n):
                s = (i + .5) * L / n
                it.append((f"L{k} a {s:.0f} m", ponto_em(p, s)[0], lado))
        return self._folha(it, "delimitadores", pagina, colunas, linhas, px) if it else dict(erro="Não há delimitador.")

    # =========================================================== validação
    def _pontas_soltas(self):
        out = []
        for k, x in self.est["delim"].items():
            p = x["pts"]
            if math.dist(p[0], p[-1]) < .001:
                continue
            for q in (p[0], p[-1]):
                g = ponto(q)
                d = [linha(self._lim[i][1]).distance(g) for i in self._ilim.intersects(g.buffer(30, 4).boundingBox())]
                d += [linha(y["pts"]).distance(g) for j, y in self.est["delim"].items() if j != k] + [self._borda(q)]
                if min(d) > .02:
                    out.append((k, q, min(d)))
        return out

    def _paralelos(self):
        """Trechos de delimitador que repetem uma linha existente: vão ao lado dela, a poucos metros."""
        out, d = [], self.minimo("paralelo_mm")
        for k, x in self.est["delim"].items():
            p, L, junto, q = x["pts"], comprimento(x["pts"]), 0, None
            for s in np.arange(d * 1.5, L - d * 1.5, 5.0):
                a = ponto_em(p, s)[0]
                g = ponto(a)
                if min((linha(self._lim[i][1]).distance(g) for i in self._ilim.intersects(g.buffer(d, 4).boundingBox())), default=99) < d:
                    junto += 5
                    q = a
            if junto > 4 * d:
                out.append((k, q, junto))
        return out

    def _fora_da_imagem(self):
        """(conjuntos com indício de construção fora da mancha, vazios sem indício dentro dela), maiores que o mínimo da norma."""
        m, x0, y1 = self._mancha_imagem()
        f, minimo = self._faces(), self.minimo("area_min_mm2")
        c = self._carimba({1: dict(g=self._mancha())}, m.shape, x0, y1) == 1 if any(x["v"] is True for x in f.values()) else np.zeros(m.shape, bool)
        a = self._carimba({1: dict(g=self._area())}, m.shape, x0, y1) == 1
        geo, out = (x0, V.CELULA, 0, y1, 0, -V.CELULA), []
        for z in (m & ~c & a, ~m & c & a):
            z = V.abre(z, 4)
            l = []
            for p in V.poligonos(z, geo, minimo / 2):
                g = poligono(p)
                if g.area() >= minimo:
                    l.append((r1(dentro(g)), round(g.area())))
            out.append(l)
        return out

    def _apontamentos(self):
        """[(tipo, descrição, id, ponto)]"""
        e, f, minimo = [], self._faces(), self.minimo("area_min_mm2")
        for k, x in f.items():
            if x["v"] is None:
                e.append(("face", "Face com decisões diferentes nos dois pedaços juntados: decida" if x.get("conflito") else "Face por decidir", k, dentro(x["g"])))
        for h in self._furos():
            if h["situacao"] != "aceito":
                e.append(("furo", f"Furo de {h['m2']} m² na mancha: " + ("preencher" if h["situacao"] == "preencher" else "preencher ou aceitar com motivo"), h["faces"][0] if h["faces"] else 0, h["centro"]))
        for p in partes_area(self._mancha()):
            g = poligono(p)
            if g.area() < minimo and contorno(g).distance(self._borda_g) > .5:
                e.append(("minimo", f"Mancha isolada de {g.area():.0f} m², menor que {minimo:.0f} m²: não entra como área edificada", 0, dentro(g)))
            elif g.area() < minimo / 10:
                e.append(("incomum", f"Pedaço de {g.area():.0f} m² encostado na moldura: a área edificada continua do outro lado, ou sobrou de pista ou canteiro?", 0, dentro(g)))
        for x in self._passagens():
            if not x["aceita"]:
                e.append(("passagem", f"Passagem com menos de {self.minimo('passagem_mm'):.0f} m de largura ligando duas áreas edificadas: sem construção, tire-a e feche cada lado; com construção, use justificar()", x["faces"][0] if x["faces"] else 0, x["centro"]))
        for k, q, d in self._pontas_soltas():
            e.append(("ponta", f"Delimitador com ponta solta, a {d:.1f} m da linha mais próxima", f"L{k}", q))
        for k, l in self._sem_uso():
            for p in l:
                e.append(("sem_uso", "Delimitador que não separa nada: mesma decisão dos dois lados. Rode limpar()", f"L{k}", ponto_em(p, comprimento(p) / 2)[0]))
        for k, x in self.est["delim"].items():
            if not linha(x["pts"]).isSimple():
                e.append(("geometria", "Delimitador cruza a si mesmo", f"L{k}", x["pts"][0]))
        for k, q, n in self._paralelos():
            e.append(("incomum", f"Delimitador corre {n:.0f} m ao lado de uma linha que já fecha o polígono: use a linha", f"L{k}", q))
        curvas = self._curvas()[1]
        for k, x in self.est["delim"].items():
            for p in self._na_curva(linha(x["pts"]), curvas):
                e.append(("incomum", f"Delimitador corre {comprimento(p):.0f} m em cima de uma curva de nível: confira se segue a borda das construções na imagem", f"L{k}", ponto_em(p, comprimento(p) / 2)[0]))
        for q in self._quase():
            e.append(("incomum", f"Linha vizinha para a {q['falta_m']} m de outra, sem tocar: a face só fecha com a tolerância; peça a correção na subfase dela", "", q["centro"]))
        campos = QgsFields()
        d = self.modelo["camadas"]["centroide_area_edificada_p"]
        for a in d["atributos"]:
            campos.append(QgsField(a["nome"], TIPO[a["tipo"].split("(")[0]]))
        ctx = QgsExpressionContext()
        ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(None))
        ctx.setFields(campos)
        for k, x in f.items():
            if x["v"] is not True:
                continue
            at = dict(nome=x.get("nome"), assentamento_precario=x.get("precario"))
            q = QgsFeature(campos)
            for i, a in enumerate(d["atributos"]):
                v = at.get(a["nome"])
                q.setAttribute(i, v if v is not None else NULL)
                if a["obrigatorio"] and str(v) not in a["valores"]:
                    e.append(("atributo", f"{a['nome']} = {v}: a preencher ou fora do domínio", k, dentro(x["g"])))
            ctx.setFeature(q)
            for r in d["regras"]:
                if QgsExpression(r["regra"]).evaluate(ctx):
                    e.append(("atributo", r["descricao"], k, dentro(x["g"])))
        if self.est["imagem"]:
            fora, vazios = self._fora_da_imagem()
            for t, l in (("Conjunto com indício de construção fora da área edificada", fora), ("Vazio sem indício de construção dentro da área edificada", vazios)):
                for q, a in l:
                    if not any(math.dist(q, j["p"]) < 60 for j in self.est["justificados"]):
                        e.append(("imagem", f"{t}: {a} m². Olhe e corrija, ou use justificar()", 0, q))
        return e

    def justificar(self, centro, motivo):
        """Registra por que um apontamento 'imagem' ou 'passagem' de validar() não é erro (galpão isolado, praça, casas ao longo de uma rua). centro: o ponto do apontamento."""
        self._antes()
        for c in ([centro] if isinstance(centro[0], (int, float)) else centro):
            self.est["justificados"].append(dict(p=list(c), motivo=motivo))
        self._guardar("justificar", motivo=motivo)
        return dict(justificados=len(self.est["justificados"]))

    def validar(self, camada=True):
        """Faces, furos, mínimos, pontas, atributos e comparação com a imagem. Cria a camada de apontamentos no projeto."""
        e = self._apontamentos()
        if camada:
            self._memoria("Área edificada: apontamentos", "Point", self.est["crs"], ["tipo", "descricao", "id"], [(ponto(q), [t, d, k]) for t, d, k, q in e], "#ff0000", 2.5)
        s = collections.Counter(t for t, _, _, _ in e)
        return dict(erros=sum(v for t, v in s.items() if t != "incomum"), incomuns=s["incomum"], resumo=dict(s),
                    exemplos=[dict(tipo=t, descricao=d, id=k, centro=r1(q)) for t, d, k, q in sorted(e, key=lambda x: x[0] == "incomum")][:40])

    # ============================================================ gravação
    def _moldura_exata(self, crs):
        b = QgsGeometry.fromWkt(self.est["area"])
        b.transform(self._tr(GEO, crs))
        return QgsGeometry(b.constGet().boundary())

    def _solda(self, c, inserir):
        """Coordenada exata, no sistema da camada c, de cada ponta de delimitador que toca linha de outra camada. Sem isso o DSGTools não fecha a face.

        Se a ponta cai no meio de um segmento da via, põe ali um vértice na via (em edição), como faz o workflow oficial; a forma da via não muda.
        """
        t, volta, borda = self._tr(self.est["crs"], c.crs()), None, self._moldura_exata(c.crs())
        exato, postos, sem = {}, collections.Counter(), []
        camadas = [x for l in "RFHO" for x in self._camadas_de(l)]
        for k, x in self.est["delim"].items():
            for q in {tuple(x["pts"][0]), tuple(x["pts"][-1])}:
                g = t.transform(QgsPointXY(*q))
                if self._borda(q) < .05:
                    exato[q] = borda.nearestPoint(QgsGeometry.fromPointXY(g)).asPoint()
                    continue
                melhor = None
                for v in camadas:
                    tv = self._tr(self.est["crs"], v.crs())
                    p = tv.transform(QgsPointXY(*q))
                    r = tv.transformBoundingBox(QgsRectangle(q[0] - 1, q[1] - 1, q[0] + 1, q[1] + 1))
                    volta = self._tr(v.crs(), self.est["crs"])
                    for f in v.getFeatures(QgsFeatureRequest().setFilterRect(r)):
                        _, na, dep, _ = f.geometry().closestSegmentWithContext(p, 0.0)
                        m = volta.transform(na)
                        d = math.dist(q, (m.x(), m.y()))
                        if d < .05 and (melhor is None or d < melhor[0]):
                            melhor = (d, v, f, na, dep)
                if melhor is None:
                    continue  # toca só outro delimitador, que já tem o vértice
                _, v, f, na, dep = melhor
                vi = [f.geometry().vertexAt(i) for i in (dep - 1, dep)]
                perto = min(vi, key=lambda z: math.hypot(z.x() - na.x(), z.y() - na.y()))
                m = volta_m = self._tr(v.crs(), self.est["crs"])
                a, b = volta_m.transform(QgsPointXY(perto)), m.transform(na)
                if math.dist((a.x(), a.y()), (b.x(), b.y())) < .02:
                    na = QgsPointXY(perto)
                elif inserir:
                    if not v.isEditable() and not v.startEditing():
                        sem.append(dict(camada=v.name(), centro=r1(q)))
                        continue
                    v.beginEditCommand("Agente de área edificada: vértice no encontro")
                    v.insertVertex(na.x(), na.y(), f.id(), dep)
                    v.endEditCommand()
                    postos[v.id()] += 1
                else:
                    sem.append(dict(camada=v.name(), centro=r1(q)))
                exato[q] = self._tr(v.crs(), c.crs()).transform(na) if v.crs() != c.crs() else na
        return exato, postos, sem

    def _unidas(self):
        """Áreas edificadas prontas: faces vizinhas com os mesmos atributos numa só. [dict(g, at, faces, c)], c = lugar do centroide."""
        out, por = [], collections.defaultdict(list)
        for k, x in self._faces().items():
            if x["v"] is True:
                por[(x.get("nome"), x.get("precario"))].append(k)
        for (nome, pre), ks in por.items():
            f = {k: self._faces()[k]["g"] for k in ks}
            for q in partes_area(G.une_faces(list(f.values()))):
                g = poligono(q)
                den = [k for k in ks if g.contains(f[k].pointOnSurface())]
                # no meio da maior quadra, para não cair em cima de rua
                out.append(dict(g=g, at=dict(nome=nome, assentamento_precario=pre), faces=den, c=dentro(max((f[k] for k in den), key=lambda x: x.area()))))
        return out

    def _saidas(self, por_quadra=False):
        """[(camada, geometria em metros, atributos, chave)]"""
        for x in self.est["delim"].values():  # vértice duplicado, do banco ou de um corte, sai aqui; as pontas ficam exatas
            p = x["pts"]
            q = [p[0]] + [b for a, b in zip(p, p[1:-1]) if math.dist(a, b) >= .02 and math.dist(b, p[-1]) >= .02] + [p[-1]]
            x["pts"] = [list(z) for z in q]
        out = [("delimitador_area_edificada_l", linha(x["pts"]), {}, f"L{k}") for k, x in self.est["delim"].items()]
        if por_quadra:
            return out + [("centroide_area_edificada_p", ponto(dentro(x["g"])), dict(nome=x.get("nome"), assentamento_precario=x.get("precario")), f"c{k}") for k, x in self._faces().items() if x["v"] is True]
        return out + [("centroide_area_edificada_p", ponto(x["c"]), x["at"], f"c{i}") for i, x in enumerate(self._unidas())]

    def gravar(self, mesmo_com_pendencias=False, salvar=False, vertices=True, por_quadra=False, poligonos=None):
        """Põe delimitadores, centroides e polígonos no banco. Por padrão deixa em edição, para o operador conferir e salvar. Regravar troca só o que o agente gravou.

        Quadras vizinhas com os mesmos atributos saem unidas num polígono só de cobter_area_edificada_a, com um centroide.
        por_quadra: True grava um centroide em cada quadra, para montar os polígonos com o workflow do DSGTools, em que toda rua é limite.
        vertices: põe na via, ferrovia ou rio o vértice em que o delimitador encosta (a forma não muda).
        poligonos: só com por_quadra=True. True grava também os polígonos; None refaz só se o banco já os tiver na área; False não toca neles.
        """
        if not self.est["destino"]:
            return dict(erro="Diga o banco em definir(banco=...) ou use criar_banco().")
        if not por_quadra:
            if "cobter_area_edificada_a" not in self.est["destino"]:
                return dict(erro="Sem cobter_area_edificada_a no banco não dá para unir: um centroide só não diz quais quadras fazem parte. Abra a camada ou use por_quadra=True.")
            if poligonos is False:
                return dict(erro="As áreas unidas precisam do polígono; poligonos=False só vale com por_quadra=True.")
            poligonos = True
        v, s = self.validar(), self.situacao()
        pend = {k: x for k, x in dict(erros=v["erros"], janelas_por_ver=s["janelas_por_ver"]).items() if x}
        pend, rev = self._divide(pend)
        if pend and not mesmo_com_pendencias:
            return dict(erro="Há pendências; resolva ou chame com mesmo_com_pendencias=True e diga por quê.", pendencias=pend, para_o_revisor=rev, exemplos=v["exemplos"][:8])
        por, cont, novos = collections.defaultdict(list), {}, {}
        for x in self._saidas(por_quadra):
            por[x[0]].append(x)
        pol, aviso = "cobter_area_edificada_a", None
        if pol in self.est["destino"] and poligonos is not False:
            meus = set(self.est["gravadas"].get(pol, []))
            dentro_, fora_ = self._poligonos_do_banco()
            # os que já estavam na área são refeitos junto; os que passam da moldura são do vizinho e ficam
            self.est["exclui_ids"][pol] = [[f, i] for f, i in dentro_ if i not in meus]
            if fora_:
                aviso = f"{len(fora_)} polígono(s) de {pol} passam da moldura e não foram tocados (fid {', '.join(map(str, fora_))}): confira a sobreposição ou refaça no DSGTools."
            if poligonos is None:
                poligonos = bool(dentro_)
        if poligonos and pol in self.est["destino"]:
            por[pol] = [(pol, x["g"], x["at"], f"a{i}") for i, x in enumerate(self._unidas())]
        postos, sem = collections.Counter(), []
        for n in set(por) | set(self.est["gravadas"]) | set(self.est["exclui_ids"]):
            if n not in self.est["destino"]:
                continue
            if n == pol and poligonos is False:
                novos[n] = self.est["gravadas"].get(n, [])
                continue
            c = self._camada(self.est["destino"][n])
            exato = {}
            if n.startswith("delimitador"):
                exato, postos, sem = self._solda(c, vertices)
            if not c.isEditable() and not c.startEditing():
                return dict(erro=f"A camada {n} não aceita edição.")
            c.beginEditCommand("Agente de área edificada")
            # as do banco saem pelo fid, porque o campo id pode estar vazio ou repetido; o fid negativo, de feição não salva, muda ao salvar
            sai = self.est["exclui_ids"].get(n, [])
            ids = set(self.est["gravadas"].get(n, [])) | {i for f, i in sai if f < 0 and i not in ("", "NULL", "None")}
            fids = {f for f, _ in sai}
            if ids or fids:
                c.deleteFeatures([q.id() for q in c.getFeatures(QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)) if q.id() in fids or str(q["id"]) in ids])
            t, nomes, fs = self._tr(self.est["crs"], c.crs()), c.fields().names(), []
            for _, g, at, k in por.get(n, []):
                if n.startswith("delimitador"):
                    p = [tuple(q) for q in partes_linha(g)[0]]
                    g = QgsGeometry.fromPolylineXY([exato.get(q) or t.transform(QgsPointXY(*q)) for q in p])
                else:
                    g = QgsGeometry(g)
                    g.transform(t)
                if QgsWkbTypes.isMultiType(c.wkbType()):
                    g.convertToMultiType()
                q, u = QgsFeature(c.fields()), str(uuid.uuid4())
                q.setGeometry(g)
                for a, z in dict(at, id=u, geocodigo=u).items():
                    if a in nomes:
                        q.setAttribute(a, z if z is not None else NULL)
                fs.append(q)
                novos.setdefault(n, []).append(u)
            if fs and not c.addFeatures(fs):
                c.destroyEditCommand()
                return dict(erro=f"O QGIS recusou as feições em {n}.")
            c.endEditCommand()
            cont[n] = len(fs)
        self.est["gravadas"] = novos
        rot = self.rotinas_dsgtools(vertices)            # antes de salvar: a correção entra na mesma edição
        extra = {i for i in (c.id() for x in "RFHO" for c in self._camadas_de(x)) if self._camada(i).name() in rot.get("vertices_postos", {})}
        vert = {self._camada(i).name(): q for i, q in postos.items()}
        self._poe_duvidas()
        if salvar:
            for i in list(set(postos) | extra) + [self.est["destino"][n] for n in cont]:
                c = self._camada(i)
                if c.isEditable() and not c.commitChanges():
                    return dict(erro=f"Falha ao salvar {c.name()}.", detalhe=c.commitErrors())
        self.est.update(gravadas=novos, exclui_ids={}, por_quadra=por_quadra)
        self._lim = None  # as vias podem ter ganhado vértices
        self._guardar("gravar", feicoes=cont, salvo=salvar, pendencias=pend)
        conf = self.conferir()
        if self._em_teste():
            aviso = "Imagem só de teste: o que foi gravado não é produto. " + (aviso or "")
        return dict(feicoes=cont, salvo=salvar, pendencias=pend, para_o_revisor=rev, vertices_postos=vert, pontas_sem_vertice=sem, rotinas_dsgtools=rot, conferencia=conf, relatorio=self._conta_ao_revisor(self.relatorio()["arquivo"]), **(dict(aviso=aviso) if aviso else {}))

    def _poligonos_do_banco(self):
        """cobter_area_edificada_a no banco: ([(fid, id)] dos que estão na área, [fid] dos que passam da moldura)."""
        c, area, a, b = self._camada(self.est["destino"]["cobter_area_edificada_a"]), self._area(), [], []
        t = self._tr(c.crs(), self.est["crs"])
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if g.isEmpty() or g.intersection(area).area() < 1:
                continue
            if g.difference(area).area() > max(5, 1e-6 * area.area()):
                b.append(f.id())
            else:
                a.append((f.id(), str(f["id"])))
        return a, b

    def conferir(self, dsgtools=False):
        """Remonta os polígonos do que está no banco, sem tolerância nenhuma, como faz o DSGTools: linhas no sistema da camada, faces, centroides.

        dsgtools=True roda também o algoritmo oficial, se o complemento estiver instalado.
        """
        cd, cc = (self._camada(self.est["destino"][n]) for n in ("delimitador_area_edificada_l", "centroide_area_edificada_p"))
        crs, ls = cd.crs(), []
        cam = [cd] + [c for x in "RFHO" for c in self._camadas_de(x)]
        b = self._area().boundingBox().buffered(5)
        for c in cam:
            t = self._tr(c.crs(), crs)
            for f in c.getFeatures(QgsFeatureRequest().setFilterRect(self._tr(self.est["crs"], c.crs()).transformBoundingBox(b))):
                g = QgsGeometry(f.geometry())
                if c.crs() != crs:
                    g.transform(t)
                ls.append(g)
        u = QgsGeometry.unaryUnion(ls + [self._moldura_exata(crs)])
        volta, area = self._tr(crs, self.est["crs"]), self._area()
        fs = []
        for g in QgsGeometry.polygonize([linha(p) for p in partes_linha(u)]).asGeometryCollection():
            g.transform(volta)
            if area.contains(g.pointOnSurface()):
                fs.append(g)
        if not self.est["por_quadra"]:
            return self._confere_unidas(fs, cd, cc, dsgtools)
        ind, n = G.indice(fs), collections.Counter()
        t = self._tr(cc.crs(), self.est["crs"])
        fora = 0
        for f in cc.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if not g.intersects(area):
                continue
            i = next((i for i in ind.intersects(g.boundingBox()) if fs[i].contains(g)), None)
            if i is None:
                fora += 1
            else:
                n[i] += 1
        m = G.une_faces([fs[i] for i in n])
        nossa = self._mancha()
        dif = m.symDifference(nossa).area() if not m.isEmpty() and not nossa.isEmpty() else max(m.area(), nossa.area(), 0)
        fur = [round(h.area()) for h in G.furos(m) if self._masc is None or not any(z.contains(h.pointOnSurface()) for z in self._masc)] if not m.isEmpty() else []
        r = dict(faces=len(fs), com_centroide=len(n), centroides_repetidos=sum(v - 1 for v in n.values() if v > 1), centroides_sem_face=fora, area_ha=round(m.area() / 1e4, 1) if not m.isEmpty() else 0,
                 diferenca_m2=round(dif), furos_m2=fur)
        r["ok"] = not (r["centroides_repetidos"] or fora or dif > max(5, 1e-6 * area.area()))
        if "cobter_area_edificada_a" in self.est["destino"]:
            c, gs = self._camada(self.est["destino"]["cobter_area_edificada_a"]), []
            t = self._tr(c.crs(), self.est["crs"])
            for f in c.getFeatures():
                g = QgsGeometry(f.geometry())
                g.transform(t)
                g = g.intersection(area)
                if g.area() > 1:
                    gs.append(g)
            if gs:
                tudo = G.une(gs)
                r["poligonos"] = dict(feicoes=len(gs), sobrepostos_m2=round(sum(g.area() for g in gs) - tudo.area()), diferenca_m2=round(tudo.symDifference(nossa).area()))
                r["ok"] = r["ok"] and max(r["poligonos"]["sobrepostos_m2"], r["poligonos"]["diferenca_m2"]) <= max(5, 1e-6 * area.area())
        if dsgtools:
            r["dsgtools"] = self._tenta_dsgtools(cd, cc)
        return r

    def _tenta_dsgtools(self, cd, cc, limites=None):
        try:
            return self._dsgtools(cd, cc, limites)
        except Exception as x:  # o algoritmo oficial para na primeira geometria inválida
            return f"O DSGTools parou: {str(x).strip().splitlines()[-1][:300]}"

    def _confere_unidas(self, fs, cd, cc, dsgtools):
        """fs: faces que as linhas do banco formam. Cada polígono do banco tem de ser a soma exata de algumas delas, com um centroide."""
        area, cp = self._area(), self._camada(self.est["destino"]["cobter_area_edificada_a"])
        pol = [(g.intersection(area), at) for _, g, at in self._le_poligonos(cp) if g.intersection(area).area() > 1]
        den = [[f for f in fs if g.contains(f.pointOnSurface())] for g, _ in pol]
        fora_linha = sum(g.symDifference(G.une_faces(d)).area() if d else g.area() for (g, _), d in zip(pol, den))
        t, n, fora, difere = self._tr(cc.crs(), self.est["crs"]), collections.Counter(), 0, 0
        for f in cc.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if not g.intersects(area):
                continue
            i = next((i for i, (p, _) in enumerate(pol) if p.contains(g)), None)
            if i is None:
                fora += 1
            else:
                n[i] += 1
                difere += str(limpo(f["assentamento_precario"])) != str(pol[i][1].get("assentamento_precario"))
        m, nossa = G.une([g for g, _ in pol]), self._mancha()
        viz = sum(1 for i, (g, a) in enumerate(pol) for h, b in pol[i + 1:] if a == b and g.boundingBox().buffered(1).intersects(h.boundingBox()) and contorno(g).intersection(contorno(h)).length() > 1)
        folga = max(5, 1e-6 * area.area())
        r = dict(poligonos=len(pol), faces_unidas=sum(map(len, den)), centroides=sum(n.values()) + fora, sem_centroide=len(pol) - len(n), centroides_repetidos=sum(v - 1 for v in n.values()), centroides_fora=fora,
                 atributos_diferentes=difere, vizinhos_por_unir=viz, sobrepostos_m2=round(sum(g.area() for g, _ in pol) - m.area()) if pol else 0, fora_das_linhas_m2=round(fora_linha),
                 area_ha=round(m.area() / 1e4, 1) if pol else 0, diferenca_m2=round(m.symDifference(nossa).area() if pol and not nossa.isEmpty() else max(0, m.area(), nossa.area())),
                 furos_m2=[round(h.area()) for g, _ in pol for h in G.furos(g)])
        r["ok"] = not (r["sem_centroide"] or r["centroides_repetidos"] or fora or difere or viz) and max(r["sobrepostos_m2"], r["fora_das_linhas_m2"], r["diferenca_m2"]) <= folga
        if dsgtools:
            r["dsgtools"] = self._tenta_dsgtools(cd, cc, self._so_contorno(cd))
        return r

    def _so_contorno(self, cd):
        """Camada temporária com os pedaços de via, ferrovia e hidrografia que são contorno das áreas unidas. Com as ruas de dentro, o DSGTools fecharia só a quadra do centroide."""
        crs, ls = cd.crs(), []
        b = self._area().boundingBox().buffered(5)
        for c in [c for x in "RFHO" for c in self._camadas_de(x)]:
            t = self._tr(c.crs(), crs)
            for f in c.getFeatures(QgsFeatureRequest().setFilterRect(self._tr(self.est["crs"], c.crs()).transformBoundingBox(b))):
                g = QgsGeometry(f.geometry())
                g.transform(t)
                ls.append(g)
        so_delim = [QgsGeometry(f.geometry()) for f in cd.getFeatures()]
        u = QgsGeometry.unaryUnion(ls + so_delim + [self._moldura_exata(crs)])
        volta, borda = self._tr(crs, self.est["crs"]), contorno(self._mancha()).buffer(.05, 2)
        delim = [linha(x["pts"]).buffer(.05, 2) for x in self.est["delim"].values()]
        out = QgsVectorLayer(f"LineString?crs={crs.authid()}", "contorno", "memory")
        fs = []
        for p in partes_linha(u):
            g = linha(p)
            m = QgsGeometry(g)
            m.transform(volta)
            if borda.contains(m) and not any(d.contains(m) for d in delim):
                f = QgsFeature()
                f.setGeometry(g)
                fs.append(f)
        out.dataProvider().addFeatures(fs)
        return [out]

    def _le_poligonos(self, c):
        """[(fid, geometria em metros, atributos)]"""
        t, out = self._tr(c.crs(), self.est["crs"]), []
        nomes = [n for n in ("nome", "assentamento_precario") if n in c.fields().names()]
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if not g.isEmpty() and g.intersects(self._area()):
                out.append((f.id(), g, {n: limpo(f[n]) for n in nomes}))
        return out

    def _dsgtools(self, cd, cc, limites=None):
        from qgis.core import QgsApplication
        alg = "dsgtools:buildpolygonsfromcenterpointsandboundariesalgorithm"
        if not QgsApplication.processingRegistry().algorithmById(alg):
            return "O DSGTools não está instalado ou ativo neste QGIS."
        import processing
        mold = QgsVectorLayer(f"Polygon?crs={GEO}", "moldura", "memory")
        f = QgsFeature()
        f.setGeometry(QgsGeometry.fromWkt(self.est["area"]))
        mold.dataProvider().addFeatures([f])
        p, limites = QgsProject.instance(), limites or [c for x in "RFHO" for c in self._camadas_de(x)]
        negra = [n for n in cc.fields().names() if n != "assentamento_precario"]
        r = processing.run(alg, dict(INPUT_CENTER_POINTS=cc, ATTRIBUTE_BLACK_LIST=negra, BOUNDARY_LINE_LAYER=cd, CONSTRAINT_LINE_LAYERS=limites,
                                     CONSTRAINT_POLYGON_LAYERS=[c for n in self.par["mascaras"]["camadas"] for c in p.mapLayersByName(n)], GEOGRAPHIC_BOUNDARY=mold, MERGE_OUTPUT_POLYGONS=True,
                                     CHECK_INVALID_GEOMETRIES_ON_OUTPUT_POLYGONS=True, CHECK_UNUSED_BOUNDARY_LINES=True, SUPPRESS_AREA_WITHOUT_CENTROID_FLAG=True, GROUP_BY_SPATIAL_PARTITION=False,
                                     OUTPUT_POLYGONS="memory:", INVALID_POLYGON_LOCATION="memory:", UNUSED_BOUNDARY_LINES="memory:", FLAGS="memory:"))
        soltas = processing.run("dsgtools:identifydangles", dict(INPUT=cd, SELECTED=False, INPUT_IS_BOUDARY_LAYER=True, TOLERANCE=1e-5, LINEFILTERLAYERS=limites, POLYGONFILTERLAYERS=[],
                                                                 IGNORE_DANGLES_ON_UNSEGMENTED_LINES=False, GEOGRAPHIC_BOUNDARY=mold, FLAGS="memory:"))["FLAGS"]
        t, ha = self._tr(cc.crs(), self.est["crs"]), 0
        # a ponta que termina na moldura não é solta
        borda = self._moldura_exata(cd.crs()).buffer(1e-6 if cd.crs().isGeographic() else .1, 2)
        n_soltas = sum(not f.geometry().intersects(borda) for f in soltas.getFeatures())
        metros = QgsVectorLayer(f"MultiPolygon?crs={self.est['crs']}", "faces", "memory")
        for f in r["OUTPUT_POLYGONS"].getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            ha += g.area() / 1e4
            g.convertToMultiType()
            q = QgsFeature()
            q.setGeometry(g)
            metros.dataProvider().addFeatures([q])
        # o DSGTools mede o furo na unidade da camada: em graus ele acusa todos, por isso vai uma cópia em metros
        furos = processing.run("dsgtools:identifysmallholes", dict(INPUT_LAYER_LIST=[metros], MAX_HOLE_SIZE=self.minimo("furo_min_mm2"), OUTPUT="memory:"))["OUTPUT"]
        return dict(poligonos=r["OUTPUT_POLYGONS"].featureCount(), area_ha=round(ha, 1), delimitadores_nao_utilizados=r["UNUSED_BOUNDARY_LINES"].featureCount(),
                    poligonos_invalidos=r["INVALID_POLYGON_LOCATION"].featureCount(), centroides_em_conflito=r["FLAGS"].featureCount(),
                    pontas_soltas=n_soltas, furos_menores_que_o_minimo=furos.featureCount())

    # ============================================================= corretor
    def carregar_do_destino(self):
        """Modo corretor: traz do banco delimitadores, centroides e polígonos da área, para corrigir com as mesmas ferramentas.

        Reconhece sozinho se o banco tem um centroide por área unida ou um por quadra; est["por_quadra"] guarda, e gravar(por_quadra=...) decide como sai.
        """
        self.est["so_flags"] = True
        self._antes()
        area, exc, cent = self._area(), {}, []
        perto = area.buffer(.5, 4)
        self.est.update(delim={}, prox=1, decisoes=[], faces={}, prox_face=1, gravadas={}, furos_aceitos=[], justificados=[], fontes=[], divergencias=[])
        for n in ("delimitador_area_edificada_l", "centroide_area_edificada_p"):
            c = self._camada(self.est["destino"][n])
            t = self._tr(c.crs(), self.est["crs"])
            for f in c.getFeatures():
                g = QgsGeometry(f.geometry())
                g.transform(t)
                if g.isEmpty() or not g.intersects(perto):
                    continue
                exc.setdefault(n, []).append([f.id(), str(f["id"])])
                if n.startswith("d"):
                    for p in partes_linha(g):
                        self.est["delim"][str(self.est["prox"])] = dict(pts=[list(q) for q in p], origem="banco", motivo="do banco", fid=f.id())
                        self.est["prox"] += 1
                else:
                    for q in g.asMultiPoint() if g.isMultipart() else [g.asPoint()]:
                        cent.append(dict(p=[q.x(), q.y()], v=True, precario=limpo(f["assentamento_precario"]), motivo="centroide do banco", fonte="banco",
                                         nome=limpo(f["nome"]) if "nome" in c.fields().names() else None))
        self.est["exclui_ids"] = exc
        self._fa = None
        pol = [g for _, g, _ in self._le_poligonos(self._camada(self.est["destino"]["cobter_area_edificada_a"]))] if "cobter_area_edificada_a" in self.est["destino"] else []
        fs = list(self._faces().values())
        den = [[x for x in fs if x["v"] != "mascara" and g.contains(x["g"].pointOnSurface())] for g in pol]
        self.est["por_quadra"] = not G.unidas(len({id(x) for d in den for x in d}), len(cent))
        if self.est["por_quadra"]:
            self.est["decisoes"] = cent
        else:  # o centroide vale para todas as quadras do polígono dele
            livres = list(cent)
            for g, d in zip(pol, den):
                meus = [c for c in cent if g.contains(ponto(c["p"]))]
                livres = [c for c in livres if c not in meus]
                ats = {(c["precario"], c["nome"]) for c in meus}
                a = dict(meus[0]) if meus else dict(v=True, precario=NAO, nome=None, motivo="polígono do banco, sem centroide", fonte="banco")
                if len(ats) > 1:
                    a.update(precario=None, motivo="polígono do banco, com centroides de atributos diferentes")
                self.est["decisoes"] += [dict(a, p=list(dentro(x["g"]))) for x in d]
            ja = [ponto(d["p"]) for d in self.est["decisoes"]]
            for c in livres:  # centroide fora de polígono: vale para a face em que está
                x = next((x for x in fs if x["g"].contains(ponto(c["p"]))), None)
                if x and not any(x["g"].contains(q) for q in ja):
                    self.est["decisoes"].append(c)
        self._fa = None
        for k, x in self._faces().items():
            if x["v"] is None and not x.get("conflito"):
                self.est["decisoes"].append(dict(p=list(dentro(x["g"])), v=False, precario=None, motivo="sem centroide no banco", fonte="banco"))
        self._guardar("carregar_do_destino", delimitadores=len(self.est["delim"]))
        return self.situacao()

    def flags(self):
        """Modo corretor: apontamentos do revisor ainda abertos, com a posição para ver() e as faces e delimitadores mais próximos."""
        out, f = [], self._faces()
        for s in "pla":
            for c in QgsProject.instance().mapLayersByName(f"aux_revisao_{s}"):
                t = self._tr(c.crs(), self.est["crs"])
                for x in c.getFeatures():
                    if limpo(x["corrigido"]) in (1, True):
                        continue
                    g = QgsGeometry(x.geometry())
                    g.transform(t)
                    q = (g.pointOnSurface() if s != "l" else g.interpolate(g.length() / 2)).asPoint()
                    p = ponto((q.x(), q.y()))
                    out.append(dict(camada=c.name(), fid=x.id(), descricao=limpo(x["descricao"]), observacao=limpo(x["observacao"]), centro=r1((q.x(), q.y())),
                                    face=next((k for k, y in f.items() if y["g"].contains(p)), None),
                                    delimitador=min(((round(linha(y["pts"]).distance(p), 1), int(k)) for k, y in self.est["delim"].items()), default=(None, None))[1]))
        return dict(abertos=len(out), flags=out)

    def fechar_flag(self, camada, fid, justificativa):
        """Marca o apontamento como corrigido e escreve o que foi feito. Fica em edição, sem salvar."""
        c = self._camada(camada)
        if not c.isEditable():
            c.startEditing()
        i = c.fields().indexOf("corrigido")
        c.changeAttributeValue(fid, i, True if c.fields()[i].type() == QMetaType.Type.Bool else 1)
        return dict(fechado=c.changeAttributeValue(fid, c.fields().indexOf("justificativa"), justificativa[:255]))

    # ============================================================ relatório
    def tabela_atributos(self):
        """Por camada e atributo: quantas preenchidas, valores e de onde vieram."""
        fs, out = self._faces(), []
        l = [x for x in fs.values() if x["v"] is True] if self.est["por_quadra"] else [fs[max(u["faces"], key=lambda k: fs[k]["m2"])] for u in self._unidas()]
        for a in self.modelo["camadas"]["centroide_area_edificada_p"]["atributos"]:
            k = "precario" if a["nome"] == "assentamento_precario" else a["nome"]
            v = [x for x in l if x.get(k) is not None]
            val = collections.Counter((a.get("valores") or {}).get(str(x[k]), str(x[k])) for x in v)
            fon = collections.Counter(x.get("fonte_" + k) or ("valor inicial" if k == "precario" and x[k] == NAO and x.get("fonte") != "banco" else "banco") for x in v)
            out.append(dict(camada="centroide_area_edificada_p", atributo=a["nome"], preenchidas=len(v), vazias=len(l) - len(v), valores=", ".join(f"{x} ({n})" for x, n in val.items()) or "-",
                            fontes=", ".join(f"{x}: {n}" for x, n in fon.items()) or "-"))
        return out

    def resumo(self):
        """Medidas para o relato."""
        a, m, f = self._area().area(), self._mancha(), self._faces()
        lim, total = collections.Counter(), 0
        if not m.isEmpty():
            # de que é feito o contorno: quanto é delimitador e quanto é limite que já existia
            b = contorno(m)
            total = b.length()
            resto = b
            for nome, gs in [("moldura", [self._borda_g])] + [("delimitador", [linha(x["pts"]) for x in self.est["delim"].values()])] + [(NOMES[z], [linha(p) for l, p in self._limites() if l == z]) for z in "RFHO"]:
                if gs and not resto.isEmpty():
                    r = resto.difference(G.une([g.buffer(.1, 2) for g in gs]))
                    lim[nome] += resto.length() - r.length()
                    resto = r
        ps = partes_area(m)
        return dict(area_km2=round(a / 1e6, 2), edificada_km2=round(m.area() / 1e6, 2) if ps else 0, manchas=len(ps), faces=len(f), quadras=sum(x["v"] is True for x in f.values()), centroides=sum(x["v"] is True for x in f.values()) if self.est["por_quadra"] else len(self._unidas()),
                    delimitadores=len(self.est["delim"]), km_delimitador=round(sum(comprimento(x["pts"]) for x in self.est["delim"].values()) / 1000, 2), contorno_km=round(total / 1000, 2),
                    contorno_pct={k: round(100 * v / total) for k, v in lim.items() if v > 1} if total else {}, furos_aceitos=[(x["m2"], x["motivo"]) for x in self._furos() if x["situacao"] == "aceito"],
                    decididas_por=dict(collections.Counter(x.get("fonte") for x in f.values() if x["v"] in (True, False))))

    def relatorio(self):
        """relatorio.md na pasta de trabalho."""
        v, r, s = self.validar(False), self.resumo(), self.situacao()
        t = ["# Relatório da extração de área edificada", "", f'Modelo: {s["modelo"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}. Área: {dec(r["area_km2"], 2)} km².', *self._texto_imagem(), "",
             f'Janelas conferidas: {s["janelas"] - s["janelas_por_ver"]} de {s["janelas"]}.', "", "## Resultado", "",
             f'- Área edificada: {dec(r["edificada_km2"], 2)} km², em {r["manchas"]} manchas.',
             f'- Quadras e outros pedaços fechados pelas linhas: {r["faces"]}; edificados: {r["quadras"]}. Centroides: {r["centroides"]}, ' + ("um por quadra." if self.est["por_quadra"] else "um por área; as quadras vizinhas de mesmos atributos estão unidas."),
             f'- Delimitadores: {r["delimitadores"]}, {dec(r["km_delimitador"], 2)} km.',
             "- Contorno da mancha: " + ", ".join(f"{k} {x}%" for k, x in r["contorno_pct"].items()) + ".", "- Faces decididas por: " + ", ".join(f"{k}: {n}" for k, n in r["decididas_por"].items()) + ".",
             "", "## Furos aceitos", ""] + ([f"- {m} m²: {q}" for m, q in r["furos_aceitos"]] or ["Nenhum."])
        t += ["", "## Atributos", "", "| Camada | Atributo | Preenchidas | Vazias | Valores | De onde veio |", "|---|---|---|---|---|---|"]
        t += [f'| {x["camada"]} | {x["atributo"]} | {x["preenchidas"]} | {x["vazias"]} | {x["valores"]} | {x["fontes"]} |' for x in self.tabela_atributos()]
        t += ["", "Ordem das fontes: operador, dado oficial, carta antiga do Exército, dado não oficial. A geometria é a da imagem.", "", "Divergências entre fontes:", ""]
        t += [f'- {x["campo"]} em {r1(x["p"])}: ficou {x["fica"]} ({x["fonte"]}); {x["outra_fonte"]} indicava {x["outro"]}.' for x in self.est["divergencias"]] or ["Nenhuma."]
        t += ["", "## Faces que ficaram fora", ""]
        mot = collections.defaultdict(list)
        for k, x in self._faces().items():
            if x["v"] is False:
                mot[x.get("motivo")].append(x["m2"])
        t += [f"- {m}: {len(l)} faces, {dec(sum(l) / 1e4)} ha" for m, l in mot.items()] or ["Nenhuma."]
        t += ["", "## Delimitadores", "", "| Número | Metros | Origem | Motivo |", "|---|---|---|---|"] + [f'| L{k} | {comprimento(x["pts"]):.0f} | {x["origem"]} | {x["motivo"]} |' for k, x in self.est["delim"].items()]
        t += ["", "## Validação", "", f'Erros: {v["erros"]}. A confirmar: {v["incomuns"]}.', ""] + [f'- {x["tipo"]}: {x["descricao"]} em {x["centro"]}' for x in v["exemplos"]]
        t += [f'- Justificado em {r1(x["p"])}: {x["motivo"]}' for x in self.est["justificados"]]
        q = self.est.get("rotinas")
        t += ["", "## Rotinas finais do DSGTools", ""]
        if q:
            a, o = q["achados"], q["de_outras_subfases"]
            t += [f'Achado e tratado na área: {a["geometrias_invalidas"]} geometrias inválidas ou com vértice duplicado e {a["vertices_nao_compartilhados"]} vértices não compartilhados.',
                  f'Restam nas camadas de área edificada: {sum(map(len, q["invalidas_que_restam"].values()))} e {len(q["nao_compartilhados_que_restam"])}.',
                  f'Só entre camadas de outras subfases, não corrigidos aqui: {sum(o["geometrias_invalidas"].values())} e {o["vertices_nao_compartilhados"]}. Junto da moldura, onde a linha sai da área: {q["junto_da_moldura"]}.'] + [f"- vértice não compartilhado em {p}" for p in q["nao_compartilhados_que_restam"]]
        else:
            t += ["**Não rodaram.** Ative o DSGTools e chame rotinas_dsgtools()."]
        t += ["", "## Observações das janelas", ""] + ([f"- {k}: {x}" for k, x in self.est["vistas"].items() if x != "conferida"] or ["Nenhuma."])
        t += ["", "## Passos", ""] + [f'- {x.get("hora", "")} {x["acao"]}: ' + ", ".join(f"{k}={str(z)[:120]}" for k, z in x.items() if k not in ("hora", "acao")) for x in self.est["registro"]]
        with open(self._arq("relatorio.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return dict(arquivo=self._arq("relatorio.md"), erros=v["erros"])

    def _mostra(self):
        """Espelho do trabalho, para o operador acompanhar na tela."""
        if not self.est["crs"]:
            return
        self._memoria("Área edificada: delimitadores em trabalho", "LineString", self.est["crs"], ["id", "origem"], [(linha(x["pts"]), [k, x["origem"]]) for k, x in self.est["delim"].items()], "#ff2fd0", 0.7)
        if self.est["decisoes"]:
            self._memoria("Área edificada: faces em trabalho", "Polygon", self.est["crs"], ["id", "motivo", "assentamento_precario"],
                          [(x["g"], [k, x.get("motivo"), x.get("precario")]) for k, x in self._faces().items() if x["v"] is True], "#ff3c28", 0.4)
