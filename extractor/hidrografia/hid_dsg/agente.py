# -*- coding: utf-8 -*-
"""Operações que o agente chama no QGIS. Toda função devolve um dicionário curto."""
import collections
import json
import math
import os
import re
import uuid

import numpy as np
from osgeo import gdal
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsEditorWidgetSetup, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature,
    QgsFeatureRequest, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes, NULL)
from qgis.PyQt.QtCore import QMetaType, QRectF
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen

from . import dsgtools as R
from . import imagem as V
from . import nomes as N
from . import relevo as T
from .base import GEO, SO_CONSULTA, Tarefa, busca, caixa_texto, e_osm, imagem_de, leia, limpo, matriz
from .insumos import ANA, ANA_MASSAS, CLASSES, COM_FLUXO, TIPO, Insumos, area_de, dec, linha, partes_area, partes_linha, poligono
from .rede import Rede, comprimento, ponto_em, projeta, recorta, simplifica
from .contrato import Contrato

def curva(p, passo=6.0):
    """Curva que passa pelos pontos dados (Catmull-Rom): poucos cliques não deixam o rio com quinas."""
    q, out = [p[0]] + list(p) + [p[-1]], [p[0]]
    for a, b, c, d in zip(q, q[1:], q[2:], q[3:]):
        n = max(1, int(math.dist(b, c) / passo))
        for i in range(1, n + 1):
            t = i / n
            out.append(tuple(.5 * (2 * b[k] + (c[k] - a[k]) * t + (2 * a[k] - 5 * b[k] + 4 * c[k] - d[k]) * t * t + (3 * b[k] - a[k] - 3 * c[k] + d[k]) * t ** 3) for k in (0, 1)))
    return simplifica(out, .5)


class Hidro(Contrato, Insumos, Tarefa):
    """Uma tarefa: uma área, uma imagem, um MDT e as camadas de hidrografia do banco. O estado fica na pasta."""
    def _onde(self, k):
        x = self._item(int(k) if str(k).isdigit() else k)
        return x and self._meio_de(self.rede.pts(int(k)) if str(k).isdigit() else x["geom"])

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = leia("parametros.json"), leia("modelo_hidro.json")
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, destino={}, modelo="2.0", vistas={}, registro=[], excluidas=[], exclui_ids={}, justificados={},
                        mdt=None, fontes={})
        self.rede, self.fe, self.cn, self.prox = Rede(), {}, [], 1
        self._g, self._mantidos = None, []
        if os.path.exists(self._arq("estado.json")):
            with open(self._arq("estado.json"), encoding="utf-8") as f:
                self.est.update(json.load(f))
            self.escala = escala or self.est.get("escala", self.escala)
        if os.path.exists(self._arq("feicoes.json")):
            self._abre(self._arq("feicoes.json"))
        if os.path.exists(self._arq("curvas.json")):
            with open(self._arq("curvas.json"), encoding="utf-8") as f:
                self.cn = json.load(f)

    # ============================================================== estado
    def _abre(self, arq):
        with open(arq, encoding="utf-8") as f:
            d = json.load(f)
        r = Rede()
        r.nos = {int(k): tuple(v) for k, v in d["nos"].items()}
        r.arestas = {int(k): dict(v, meio=[tuple(p) for p in v["meio"]]) for k, v in d["arestas"].items()}
        r._n, r._e = d["n"], d["e"]
        self.rede, self.fe, self.prox = r, d["fe"], d["prox"]

    def _guardar(self, acao=None, **dados):
        arq = self._arq("feicoes.json")
        if acao:
            self._registra(acao, dados)
            if os.path.exists(arq):
                ant = self._arq("desfazer")
                os.makedirs(ant, exist_ok=True)
                fila = sorted(os.listdir(ant))
                for v in fila[:-14]:
                    os.remove(os.path.join(ant, v))
                os.replace(arq, os.path.join(ant, f"{int(fila[-1][:6]) + 1 if fila else 1:06d}.json"))
        self.rede.limpa_nos()
        with open(arq, "w", encoding="utf-8") as f:
            json.dump(dict(nos=self.rede.nos, arestas=self.rede.arestas, n=self.rede._n, e=self.rede._e, fe=self.fe, prox=self.prox, exc=len(self.est["excluidas"])), f, ensure_ascii=False)
        self._grava_estado()
        self._mostra()

    def desfazer(self):
        """Volta um passo (feições; as curvas não)."""
        ant = self._arq("desfazer")
        fila = sorted(os.listdir(ant)) if os.path.isdir(ant) else []
        if not fila:
            return dict(erro="Nada para desfazer.")
        os.replace(os.path.join(ant, fila[-1]), self._arq("feicoes.json"))
        with open(self._arq("feicoes.json"), encoding="utf-8") as f:
            del self.est["excluidas"][json.load(f).get("exc", len(self.est["excluidas"])):]
        self._abre(self._arq("feicoes.json"))
        self._registra("desfazer", {})
        self._grava_estado()
        self._mostra()
        return dict(trechos=len(self.rede.arestas), outras=len(self.fe), restam=len(fila) - 1)

    @property
    def modelo(self):
        return self.modelos[self.est["modelo"]]

    def _nome_camada(self, letra, g):
        return next(n for n, c in self.modelo["camadas"].items() if c["letra"] == letra and c["geom"] == g)

    def _def(self, k):
        """Definição do modelo para um trecho (número) ou feição (código)."""
        return self.modelo["camadas"]["elemnat_trecho_drenagem_l" if isinstance(k, int) else self._nome_camada(self.fe[k]["letra"], self.fe[k]["g"])]

    def _item(self, k):
        return self.rede.arestas.get(k) if isinstance(k, int) else self.fe.get(k)

    # ============================================================ preparo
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

    def definir(self, imagem=None, area=None, banco=None, teste=False):
        """Diz com que imagem, área e banco trabalhar.

        imagem: nome ou id da camada, arquivo local ou WMS. O Google Satellite é recusado, salvo com teste=True, a pedido do operador. area: [xmin, ymin, xmax, ymax] em graus, camada de moldura (usa a seleção) ou "tela".
        banco: nome de uma camada qualquer do banco de destino; as de hidrografia abertas no projeto e do mesmo banco são achadas pelo nome.
        """
        if imagem:
            erro = self._usa_imagem(imagem, teste)
            if erro:
                return erro
        if area is not None and not self._le_area(area):
            return dict(erro="Área vazia.")
        if banco:
            ref = self._camada(banco)
            fonte = (lambda c: c.source().split("|")[0]) if ref.providerType() == "ogr" else (lambda c: re.sub(r"\s*(table|key|estimatedmetadata|srid|type|checkPrimaryKeyUnicity|sql)=.*", "", c.source()))
            dest = {}
            for n in self.modelos["2.0"]["camadas"]:
                l = [c for c in QgsProject.instance().mapLayersByName(n) if fonte(c) == fonte(ref)]
                if l:
                    dest[n] = l[0].id()
            if "elemnat_trecho_drenagem_l" not in dest:
                return dict(erro="Abra no projeto a camada elemnat_trecho_drenagem_l do mesmo banco.")
            nomes = self._camada(dest["elemnat_trecho_drenagem_l"]).fields().names()
            self.est.update(destino=dest, modelo="2.0" if "limite_legal" in nomes else "1.4")
        self._guardar("definir", imagem=imagem, banco=banco)
        return self.situacao()

    def situacao(self):
        """Onde a tarefa está e o que falta."""
        j = self.janelas() if self.est["area"] else {}
        return dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, sistema=self.est["crs"], imagem=self.est["imagem"], mdt=self.est["mdt"],
                    trechos=len(self.rede.arestas), km=round(sum(comprimento(self.rede.pts(e)) for e in self.rede.arestas) / 1000, 2),
                    outras=dict(collections.Counter(f["letra"] for f in self.fe.values())), curvas=len(self.cn), janelas=j.get("total"), janelas_por_ver=j.get("por_ver"),
                    por_preencher=len(self._faltando()), camadas_destino=len(self.est["destino"]),
                    **(dict(aviso=self._aviso_teste()) if self._aviso_teste() else {}))

    # ================================================= imagem e caminho
    def _custo(self, l0, l1, c0, c1):
        """Baixo onde há mata ciliar, mais baixo onde a água aparece entre as copas, e no fundo do vale."""
        _, m, x0, y1, mpp = self._mosaico()
        k = 6
        L, C = np.arange(l0, l1 + k, k), np.arange(c0, c1 + k, k)
        X, Y = np.meshgrid(x0 + (C + .5) * mpp, y1 - (L + .5) * mpp)
        g = self.grade
        if getattr(self, "_rel", None) is None:
            r, p = int(75 // g.cel), g.z
            f = np.pad(p, r, mode="edge")
            menor = np.min([f[r + i:r + i + p.shape[0], r + j:r + j + p.shape[1]] for i in range(-r, r + 1) for j in range(-r, r + 1)], axis=0)
            self._rel = T.Grade.__new__(T.Grade)
            self._rel.z, self._rel.gt, self._rel.cel = np.nan_to_num(p - menor), g.gt, g.cel
        z = self._rel.cota(np.stack([X.ravel(), Y.ravel()], 1)).reshape(X.shape)
        z = np.repeat(np.repeat(z, k, 0), k, 1)[:l1 - l0, :c1 - c0]
        f = np.maximum(m[l0:l1, c0:c1] / 255.0, 1.4 * self._bre[l0:l1, c0:c1] / 255.0)
        return 0.15 + 1.6 * np.clip(1.15 - f, 0, 1) + 0.3 * np.clip(z, 0, 8)

    def _traca(self, guia, alvo=None, raio=None):
        """Caminho de menor custo ao redor da guia. alvo: pontos onde pode terminar (o curso em que deságua)."""
        raio = raio or self.par["corredor_m"]["valor"]
        _, m, x0, y1, mpp = self._mosaico()
        H, W = m.shape

        def lc(p):
            return int((y1 - p[1]) / mpp), int((p[0] - x0) / mpp)
        L = comprimento(guia)
        am = [ponto_em(guia, s)[0] for s in np.arange(0, L, 10.0)] + [guia[-1]]
        cel = [lc(p) for p in am]
        k = int(raio / mpp) + 1
        l0, l1 = max(0, min(c[0] for c in cel) - k), min(H, max(c[0] for c in cel) + k + 1)
        c0, c1 = max(0, min(c[1] for c in cel) - k), min(W, max(c[1] for c in cel) + k + 1)
        if l0 >= l1 or c0 >= c1:
            return None
        ok = np.zeros((l1 - l0, c1 - c0), bool)
        yy, xx = np.mgrid[-k:k + 1, -k:k + 1]
        disco = yy * yy + xx * xx <= (raio / mpp) ** 2
        for l, c in cel:
            a, b, d, e = max(l - k, l0), min(l + k + 1, l1), max(c - k, c0), min(c + k + 1, c1)
            if a < b and d < e:
                ok[a - l0:b - l0, d - c0:e - c0] |= disco[a - l + k:b - l + k, d - c + k:e - c + k]
        fim = {(l - l0, c - c0) for l, c in map(lc, alvo or [guia[-1]])}
        fim = {q for q in fim if 0 <= q[0] < ok.shape[0] and 0 <= q[1] < ok.shape[1]}
        a = (cel[0][0] - l0, cel[0][1] - c0)
        if not fim or not (0 <= a[0] < ok.shape[0] and 0 <= a[1] < ok.shape[1]):
            return None
        r = V.caminho(self._custo(l0, l1, c0, c1), a, fim, ok)
        if not r:
            return None
        p = [(x0 + (c + c0 + .5) * mpp, y1 - (l + l0 + .5) * mpp) for l, c in r]
        return self._suave(p)

    def _suave(self, p, w=7):
        if len(p) > 4:
            q = np.array(p)
            n = len(q)
            q = np.array([q[max(0, i - min(i, n - 1 - i, w)):i + min(i, n - 1 - i, w) + 1].mean(0) for i in range(n)])
            p = [tuple(x) for x in q]
        return simplifica(p, self.par["simplificacao_m"]["valor"])

    def drenagem_do_mdt(self, area_ha=None, ajustar=True):
        """Candidatos a curso d'água: vales do MDT, com a linha levada para a mata ciliar na imagem e no fundo do vale.

        area_ha: contribuição em que o curso começa. Menor traz mais nascentes (e mais linha falsa). Substitui os candidatos anteriores.
        """
        area_ha = area_ha or self.par["area_drenagem_ha"]["valor"]
        g = self.grade
        F, R, ac = T.escoamento(np.where(np.isnan(g.z), np.nanmin(g.z) - 100, g.z))  # sem dado é baixo: a água sai por ali e não represa o vale
        W = g.z.shape[1]
        faixa = self._area().buffer(150, 4)
        motor = QgsGeometry.createGeometryEngine(faixa.constGet())
        motor.prepareGeometry()
        velhas = [e for e, r in self.rede.arestas.items() if r.get("origem") == "mdt"]
        for e in velhas:
            del self.rede.arestas[e]
        self.rede.limpa_nos()
        pontos, novos, sem = {}, 0, 0
        for i, c in enumerate(T.cadeias(R, ac, area_ha * 1e4 / g.cel ** 2)):
            p = [g.xy(k // W, k % W) for k in c["cel"]]
            if len(p) < 3:
                continue
            for q in partes_linha(linha(p).intersection(faixa)):
                q = T.alisa(simplifica(q, g.cel * .7), 2)
                if comprimento(q) < 60:
                    continue
                pai = pontos.get(c["pai"])
                chega = pai and math.dist(q[-1], p[-1]) < 2 * g.cel
                alvo = pai if chega else None  # para no primeiro contato com o curso que o recebe
                t = self._traca(q, alvo) if ajustar else None
                sem += ajustar and t is None
                t = t or q
                pontos.setdefault(i, []).extend(ponto_em(t, s)[0] for s in np.arange(0, comprimento(t), 2.0))
                a = self.rede.novo_no(t[0])
                b = (self.rede.conecta(t[-1], 25) if alvo else None) or self.rede.novo_no(t[-1])
                if a == b:
                    continue
                self.rede.nova_aresta(a, b, t[1:-1], dict(N.padrao(self.modelo["camadas"]["elemnat_trecho_drenagem_l"]), tipo=1),
                                      dict(tipo="padrao"), origem="mdt", visto=False)
                novos += 1
        self.est["fontes"]["drenagem"] = f"MDT, contribuição mínima de {area_ha} ha"
        self._guardar("drenagem_do_mdt", area_ha=area_ha, cursos=novos)
        return dict(cursos=novos, trechos=len(self.rede.arestas), sem_ajuste=int(sem), substituidos=len(velhas), proximo="apoio() e ver()")

    def completar(self, area_ha=None):
        """Segunda passada: candidatos a nascente e afluente pequeno que faltam, com contribuição menor. Não mexe no que já existe.

        Não repete vale já excluído. Traz também linha falsa: olhe cada um com ver_trechos() e exclua, com motivo, o que não tiver curso.
        """
        area_ha = area_ha or self.par["area_drenagem_2_ha"]["valor"]
        g = self.grade
        F, R, ac = T.escoamento(np.where(np.isnan(g.z), np.nanmin(g.z) - 100, g.z))
        W, minimo = g.z.shape[1], self.minimo("ponta_solta_min_mm")
        fora = [self._geo(e).buffer(50, 6) for e in self.rede.arestas] + [self._geo(k).buffer(20, 6) for k in self._massas()]
        fora += [linha(x["pts"]).buffer(50, 6) for x in self.est["excluidas"] if x.get("pts") and len(x["pts"]) > 1]
        fora, area = QgsGeometry.unaryUnion(fora), self._area()
        for c in T.cadeias(R, ac, area_ha * 1e4 / g.cel ** 2):
            p = [g.xy(k // W, k % W) for k in c["cel"]]
            if len(p) < 3:
                continue
            r = linha(p).intersection(area)
            r = r.difference(fora) if not fora.isEmpty() else r
            for q in partes_linha(r):
                q = T.alisa(simplifica(q, g.cel * .7), 2)
                perto = min(((projeta(q[-1], self.rede.pts(e)), e) for e in self.rede.arestas), key=lambda x: x[0][0], default=None)
                alvo = None
                if perto and perto[0][0] < 90:
                    v = self.rede.pts(perto[1])
                    alvo = [a for a in (ponto_em(v, s)[0] for s in np.arange(0, comprimento(v), 2.0)) if math.dist(a, q[-1]) < 120]
                    q = q + [min(alvo, key=lambda a: math.dist(a, q[-1]))] if alvo else q
                if comprimento(q) < minimo:
                    continue
                t = self._traca(q, alvo) or q
                a, b = self.rede.novo_no(t[0]), (self.rede.conecta(t[-1], 25) if alvo else None) or self.rede.novo_no(t[-1])
                if a != b:
                    self.rede.nova_aresta(a, b, t[1:-1], dict(N.padrao(self.modelo["camadas"]["elemnat_trecho_drenagem_l"]), tipo=1),
                                          dict(tipo="padrao"), origem="mdt2", visto=False)
        novos = [e for e, r in self.rede.arestas.items() if r.get("origem") == "mdt2" and not r.get("visto")]  # um novo pode ter dividido outro
        self._guardar("completar", area_ha=area_ha, ids=novos)
        return dict(novos=self.apoio(novos)["trechos"] if novos else [], proximo="ver_trechos(ids), excluir(ids, motivo)")

    def ajustar(self, ids, raio=None):
        """Refaz a linha de trechos existentes procurando a mata ciliar, a água entre as copas e o fundo do vale, a até raio metros. As pontas ficam."""
        feitos = []
        for e in [ids] if isinstance(ids, int) else list(ids):
            p = self.rede.pts(e)
            t = self._traca(p, raio=raio)
            if t and len(t) > 1:
                self.rede.arestas[e]["meio"] = t[1:-1]
                feitos.append(e)
        self._guardar("ajustar", ids=feitos, raio=raio)
        return dict(ajustados=feitos)

    def apoio(self, ids=None):
        """Indícios de cada trecho: mata na linha e ao lado (0 a 100) e profundidade do vale em metros. Pouco dos dois: suspeito."""
        _, m, x0, y1, mpp = self._mosaico()
        out = []
        for e in ids or self.rede.arestas:
            p = self.rede.pts(e)
            L = comprimento(p)
            am = [ponto_em(p, s) for s in np.arange(5, max(L, 6), 25.0)]

            def em(d):
                return [(q[0] - math.sin(a) * d, q[1] + math.cos(a) * d) for q, a in am]

            def ve(l):
                v = [m[int((y1 - y) / mpp), int((x - x0) / mpp)] for x, y in l if 0 <= int((y1 - y) / mpp) < m.shape[0] and 0 <= int((x - x0) / mpp) < m.shape[1]]
                return round(float(np.mean(v)) / 2.55) if v else None
            c = self.grade.cota([q for q, _ in am])
            vale = np.minimum(self.grade.cota(em(90)), self.grade.cota(em(-90))) - c
            g = self.rede.liga()
            out.append(dict(id=e, m=round(L), mata=ve([q for q, _ in am]), lados=ve(em(80) + em(-80)), vale_m=round(float(np.nanmedian(vale)), 1),
                            nascente=len(g[self.rede.arestas[e]["a"]]) == 1))
        return dict(trechos=out)

    # ================================================================ visão
    def _lista(self, letras=None, curvas=False):
        out = []
        if curvas:
            out += [("" if c["cota"] % 50 else c["cota"], "C", "l", [c["pts"]]) for c in self.cn]
        for k, f in self.fe.items():
            if not letras or f["letra"] in letras:
                out.append((k, f["letra"], f["g"], f["geom"]))
        if not letras or "D" in letras:
            out += [(e, "D", "l", [self.rede.pts(e)]) for e in self.rede.arestas]
        return out

    def ver(self, janela=None, centro=None, lado=None, base="imagem", vetor=True, ids=True, curvas=False, px=1200, letras=None):
        """Desenha a vista e devolve o arquivo para OLHAR. Réguas de 100 em 100 pixels; use os pixels nas outras funções com o nome da vista.

        janela: código de janelas(), ou centro=(x, y) em UTM e lado em metros. base: "imagem", "mdt" (relevo sombreado) ou uma camada do
        projeto (carta antiga). Cores: ciano drenagem (com seta), azul massa d'água, amarelo ilha, vermelho barragem, rosa elemento, laranja curva.
        """
        if janela:
            j = self.janelas()["centros"]
            if janela not in j:
                return dict(erro=f"Janela {janela} não existe.")
            centro = j[janela]
            self._abriu(janela)
        lado = lado or self.est.get("lado") or 0.032 * self.escala
        if base == "mdt":
            q = imagem_de(self.grade.sombra(centro[0], centro[1], lado, px))
        else:
            q = self._render(centro[0], centro[1], lado, px, [self._camada(self.est["imagem"] if base == "imagem" else base)])
        nome = f"vista_{janela or f'{centro[0]:.0f}_{centro[1]:.0f}_{lado:.0f}'}" + ("" if base == "imagem" else "_" + re.sub(r"\W", "", str(base))[:12])
        arq, vis = self._tela(q, self._lista(letras, curvas) if vetor else [], centro, lado, px, nome, ids)
        info = {}
        for k in vis:
            r = self._item(k)
            if r:
                a = r["at"]
                info[k] = " ".join(str(x) for x in (a.get("nome") or "-", f't{a.get("tipo")}', f'r{a.get("regime")}' if "regime" in a else "") if x)
        return dict(arquivo=arq, vista=nome, metros_por_pixel=round(lado / px, 3), feicoes=info)

    def ver_trechos(self, ids=None, pagina=1, lado=160.0, colunas=4, linhas=3, px=400):
        """Painel com um quadro no meio de cada trecho ou feição, para decidir tipo e ligação. A linha não cobre o centro."""
        ids = list(ids or self.rede.arestas)
        k = colunas * linhas
        lote = ids[(pagina - 1) * k: pagina * k]
        tot = QImage(px * colunas, px * max(1, math.ceil(len(lote) / colunas)), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        im = self._camada(self.est["imagem"])
        for i, e in enumerate(lote):
            ox, oy, l = (i % colunas) * px, (i // colunas) * px, lado
            if isinstance(e, int):
                p = self.rede.pts(e)
                c = ponto_em(p, comprimento(p) / 2)[0]
            else:
                b = self._geo(e).boundingBox()
                c, l = (b.center().x(), b.center().y()), max(lado, 1.3 * max(b.width(), b.height()))
            P.drawImage(ox, oy, self._render(c[0], c[1], l, px, [im]))
            self._desenha(P, self._lista(), c, l, px, ox, oy, ids=False, grosso=1.0, seta=False)
            P.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            a = self._item(e)["at"]
            caixa_texto(P, ox, oy, px, 18, f"{e} {a.get('nome') or ''} t{a.get('tipo')}" + (f" r{a['regime']}" if "regime" in a else "") + f"  {l:.0f} m", "#ffe600", 255)
            P.setPen(QPen(QColor("black"), 3))
            P.drawRect(QRectF(ox, oy, px, px))
        P.end()
        arq = self._arq(f"trechos_{pagina}.jpg")
        tot.save(arq, "JPG", 88)
        return dict(arquivo=arq, ids=lote, paginas=math.ceil(len(ids) / k))

    # ============================================================= edição
    def _geo(self, k):
        if isinstance(k, int):
            return linha(self.rede.pts(k))
        f = self.fe[k]
        if f["g"] == "p":
            return QgsGeometry.fromPointXY(QgsPointXY(*f["geom"]))
        return linha(f["geom"][0]) if f["g"] == "l" else poligono(f["geom"])

    def _pontos(self, pontos, vista, tracar):
        p = [self._coord(q, vista) for q in pontos]
        if tracar:
            o = [p[0]]
            for a, b in zip(p, p[1:]):
                t = self._traca([a, b], raio=max(15.0, min(self.par["corredor_m"]["valor"], math.dist(a, b) * .3)))
                o += t[1:-1] + [b] if t else [b]
            return o
        return p if len(p) < 3 else curva(p)

    def nova_drenagem(self, pontos, vista=None, tracar=False, tol=15.0, fonte="imagem", **atributos):
        """Desenha um trecho, de montante para jusante. As pontas a até tol metros da rede são ligadas a ela, com nó.

        tracar=True: você marca só alguns pontos e a linha segue a mata ciliar e o fundo do vale entre eles.
        """
        p = self._pontos(pontos, vista, tracar)
        n = [self.rede.conecta(q, tol) for q in (p[0], p[-1])]
        n = [i if i is not None else self.rede.novo_no(q) for i, q in zip(n, (p[0], p[-1]))]
        if n[0] == n[1]:
            return dict(erro="As duas pontas caíram no mesmo nó.")
        at = dict(N.padrao(self.modelo["camadas"]["elemnat_trecho_drenagem_l"]), tipo=1)
        e = self.rede.nova_aresta(n[0], n[1], p[1:-1], at, dict(tipo="padrao"), origem="agente", visto=False)
        r = self._atribui(e, atributos, fonte)
        if r:
            del self.rede.arestas[e]
            return r
        self._guardar("nova_drenagem", id=e)
        g = self.rede.liga()
        return dict(id=e, m=round(comprimento(self.rede.pts(e))), ligada=[len(g[i]) > 1 for i in n])

    def corrigir(self, id, pontos, vista=None, tracar=False, parte=0):
        """Troca só o pedaço da linha ou do contorno entre o primeiro e o último ponto dados. O resto fica como está.

        Se o ponto cai a até 15 m da ponta do trecho, a ponta (e quem chega nela) vai junto. parte: número do anel, em polígono.
        """
        p = self._pontos(pontos, vista, tracar) if isinstance(id, int) or tracar else [self._coord(q, vista) for q in pontos]
        if isinstance(id, int):
            r, l = self.rede.arestas[id], self.rede.pts(id)
            L = comprimento(l)
            s = [projeta(p[0], l)[1], projeta(p[-1], l)[1]]
            if s[0] > s[1]:
                p, s = p[::-1], s[::-1]
            ini, fim = recorta(l, 0, s[0]) if s[0] > 15 else [], recorta(l, s[1], L) if s[1] < L - 15 else []
            if not ini:
                self.rede.nos[r["a"]] = p[0]
            if not fim:
                self.rede.nos[r["b"]] = p[-1]
            r["meio"] = [q for q in ((ini[1:-1] + p) if ini else p[1:]) + (fim[1:-1] if fim else [])]
            if not fim:
                r["meio"] = r["meio"][:-1]
            m = comprimento(self.rede.pts(id))
        else:
            f = self.fe[id]
            if f["g"] == "p":
                f["geom"] = p[0]
            else:
                l = f["geom"][parte]
                L, s = comprimento(l), [projeta(q, l)[1] for q in (p[0], p[-1])]
                if f["g"] == "l":
                    if s[0] > s[1]:
                        p, s = p[::-1], s[::-1]
                    f["geom"][parte] = (recorta(l, 0, s[0])[:-1] if s[0] > 1 else []) + p + (recorta(l, s[1], L)[1:] if s[1] < L - 1 else [])
                else:  # anel: troca o lado mais parecido com o que foi desenhado
                    if s[0] > s[1]:
                        p, s = p[::-1], s[::-1]
                    m = p[len(p) // 2]
                    d = recorta(l, s[0], s[1])
                    f0 = recorta(l, s[1], L) + recorta(l, 0, s[0])[1:]
                    if projeta(m, d)[0] <= projeta(m, f0)[0]:
                        n = p[:-1] + f0
                    else:
                        n = d + p[::-1][1:]
                    f["geom"][parte] = n if math.dist(n[0], n[-1]) < 1e-6 else n + [n[0]]
                    if not poligono(f["geom"]).isGeosValid():
                        self._abre(self._arq("feicoes.json"))
                        return dict(erro="O contorno cruzaria a si mesmo; confira a ordem dos pontos.")
            f["origem"] = "agente"
            m = self._geo(id).length()
        self._guardar("corrigir", id=id)
        return dict(id=id, m=round(m))

    def dividir(self, id, ponto, vista=None):
        """Divide o trecho onde um atributo muda (canal, nome)."""
        n, es = self.rede.divide(id, self._coord(ponto, vista))
        self._guardar("dividir", id=id)
        return dict(trechos=es)

    def inverter(self, ids):
        """Troca o sentido do fluxo."""
        for e in [ids] if isinstance(ids, int) else ids:
            self.rede.inverte(e)
        self._guardar("inverter", ids=ids)
        return dict(ok=True)

    def ligar(self, id, tol=40.0):
        """Leva a ponta de jusante solta até o trecho mais próximo, com nó."""
        r = self.rede.arestas.pop(id)
        m = self.rede.conecta(self.rede.nos[r["b"]], tol)
        if m == r["b"]:
            q = self.rede.nos.pop(m)
            m = self.rede.conecta(q, tol)
            self.rede.nos[r["b"]] = q
        self.rede.arestas[id] = r
        if m is None or m == r["a"]:
            return dict(erro=f"Nenhum trecho a até {tol} m.")
        if m != r["b"]:
            r["meio"].append(self.rede.nos[r["b"]])
            r["b"] = m
        self._guardar("ligar", id=id)
        return dict(no=m)

    def excluir(self, ids, motivo):
        """Tira o que não existe ou não cabe na escala. O motivo vai para o relatório; com o motivo "refeito", não: a feição vai ser desenhada de novo."""
        if not str(motivo or "").strip():
            return dict(erro="Diga o motivo.")
        for k in ids if isinstance(ids, (list, tuple, set)) else [ids]:
            r = self.rede.arestas.get(k) if isinstance(k, int) else self.fe.get(k)
            if r is None:
                continue
            g = self._geo(k)
            c = g.pointOnSurface().asPoint()
            if motivo != "refeito":
                self.est["excluidas"].append(dict(id=k, nome=r["at"].get("nome"), origem=r.get("origem"), m=round(g.length()), centro=(round(c.x()), round(c.y())), motivo=motivo,
                                                  pts=[[round(x, 1), round(y, 1)] for x, y in self.rede.pts(k)] if isinstance(k, int) else None))
            if isinstance(k, int):
                del self.rede.arestas[k]
            else:
                del self.fe[k]
        self._guardar("excluir", ids=ids, motivo=motivo)
        return dict(trechos=len(self.rede.arestas), outras=len(self.fe))

    def _nova(self, letra, g, geom, atributos, fonte, origem):
        k = f"{letra}{self.prox}"
        self.prox += 1
        self.fe[k] = dict(letra=letra, g=g, geom=geom, at=N.padrao(self.modelo["camadas"][self._nome_camada(letra, g)]), fonte={}, origem=origem, visto=False)
        r = self._atribui(k, atributos, fonte)
        if r:
            del self.fe[k]
            return r
        return k

    def novo(self, classe, pontos, vista=None, geometria=None, fonte="imagem", **atributos):
        """Desenha uma feição: massa_dagua, ilha, barragem, elemento_hidrografico, sumidouro_vertedouro, vala, terreno_sujeito_inundacao, elemento_infraestrutura.

        pontos: um ponto [x, y] ou lista. geometria: "p", "l" ou "a"; sem ela, ponto se for um só, área se a classe ou o tipo só existe em área
        (ilha, banco de areia, rocha em água), senão linha. Corredeira em área: geometria="a".
        """
        letra = CLASSES.get(classe)
        if not letra:
            return dict(erro="Classe desconhecida.", classes=list(CLASSES))
        cams = {c["geom"]: c for c in self.modelo["camadas"].values() if c["letra"] == letra}
        so, t = list(cams), atributos.get("tipo")
        um = isinstance(pontos[0], (int, float)) or len(pontos) == 1
        if um and not isinstance(pontos[0], (int, float)):
            pontos = pontos[0]
        serve = [g for g, c in cams.items() if t is None or any(a["nome"] == "tipo" and str(t) in a.get("valores", {}) for a in c["atributos"])]
        geometria = geometria or ("p" if um else so[0] if len(so) == 1 else "a" if letra == "I" or "a" in serve and "l" not in serve else "l")
        if geometria not in so:
            return dict(erro=f"{classe} não aceita geometria {geometria}.", aceita=so)
        if geometria == "p":
            geom = self._coord(pontos if um else pontos[0], vista)
        else:
            p = [self._coord(q, vista) for q in pontos]
            if geometria == "a":
                p = p if math.dist(p[0], p[-1]) < 1e-6 else p + [p[0]]
                if len(p) < 4 or not poligono([p]).isGeosValid():
                    return dict(erro="Contorno inválido: menos de 3 pontos ou cruza a si mesmo.")
            geom = [p]
        k = self._nova(letra, geometria, geom, atributos, fonte, "agente")
        if isinstance(k, dict):
            return k
        self._guardar("novo", classe=classe, id=k)
        g = self._geo(k)
        return dict(id=k, m=round(g.length()), m2=round(g.area()), falta=[a for a, v in self.fe[k]["at"].items() if v == 9999], aviso=self._aviso_minimo(k))

    def agua(self, sementes, vista, tol=22, dentro=None, buraco="ilha", alisar=1.5, **atributos):
        """Contorna uma massa d'água a partir de um ou mais pontos dentro dela, pela cor da imagem. Olhe o resultado: margem com sombra ou
        vegetação na água pede corrigir(). Buraco do tamanho mínimo vira ilha; menor é fechado. tol: 10 (rigoroso) a 40 (tolerante).

        dentro: contorno grosseiro, em pixels, passando pela terra em volta da água. Use sempre que a cor da água existir também fora dela
        (rio barrento perto de solo exposto, telhado cinza): a água não passa desse contorno. buraco="rocha": o que sobra seco dentro da água é
        rocha nua, não ilha."""
        x, y, lado, px = self.est["vista"][vista]
        rgb = matriz(self._render(x, y, lado, px, [self._camada(self.est["imagem"])]))
        sem = [(int(q[1]), int(q[0])) for q in ([sementes] if isinstance(sementes[0], (int, float)) else sementes)]
        mpp = lado / px
        if dentro:
            dentro = self._mascara([poligono([[(float(a), -float(b)) for a, b in list(dentro) + [dentro[0]]]])], (0, 1, 0, 0, 0, -1), rgb.shape[:2])
        m = V.regiao(rgb, sem, tol, dentro)
        if not m.any():
            return dict(erro="Nada parecido em volta da semente.")
        r = max(1, int(3 / mpp))
        m = V.caixa_media(V.caixa_media(m, r) > .15, r) > .85  # fecha brilho e reflexo de até uns 6 m
        pol = V.poligonos(m, (x - lado / 2, mpp, 0, y + lado / 2, 0, -mpp), self.minimo("area_min_ilha_mm2") / 4)
        if not pol:
            return dict(erro="Área pequena demais.")
        lim = self.minimo("area_min_ilha_mm2")

        def limpa(a):
            a = simplifica(a[:-1] + [a[0]], alisar) if len(a) > 8 else a
            return T.alisa(a, 1)
        b, toca, feitas, ilhas = 3 * mpp, False, [], []
        outras = [poligono([partes_area(self._geo(m))[0][0]]).buffer(.05, 2) for m in self._massas()]
        for q0 in pol:  # sementes em águas separadas dão uma massa cada
            if area_de(q0[0]) < 500 and feitas:
                break
            ext, bur = limpa(q0[0]), [limpa(a) for a in q0[1:] if area_de(a) >= lim]
            borda = any(abs(abs(q[0] - x) - lado / 2) < b or abs(abs(q[1] - y) - lado / 2) < b for q in ext)
            g = poligono([ext] + bur).makeValid()
            for q in outras:  # não repete água já desenhada em outra vista
                if g.intersects(q):
                    g = g.difference(q)
            p = partes_area(g)
            if not p:
                continue
            ext, *bur = max(p, key=lambda a: area_de(a[0]))
            k = self._nova("M", "a", [ext] + bur, atributos, "imagem", "agente")
            if isinstance(k, dict):
                return k
            toca |= borda
            feitas.append(k)
            t = 1 if self.fe[k]["at"].get("tipo") in (1, 2) else 3
            ilhas += [self._nova("I", "a", [a], dict(tipo=t), "imagem", "agente") if buraco == "ilha" else self._nova("E", "a", [a], dict(tipo=8), "imagem", "agente") for a in bur]
        if not feitas:
            return dict(erro="Essa água já está desenhada.")
        k = feitas[0]
        self._guardar("agua", ids=feitas, tol=tol)
        return dict(id=k, m2=round(self._geo(k).area()), separadas=feitas[1:], ilhas=ilhas, falta=[a for a, v in self.fe[k]["at"].items() if v == 9999],
                    aviso="Encosta na borda da vista: use vista maior ou una com unir_massas()." if toca else self._aviso_minimo(k))

    def unir_massas(self, ids):
        """Junta massas d'água que se tocam; ficam os atributos da primeira."""
        g = QgsGeometry.unaryUnion([self._geo(k).buffer(1.5, 4) for k in ids]).buffer(-1.5, 4)
        p = partes_area(g)
        if len(p) != 1:
            return dict(erro="Elas não se tocam.")
        lim = self.minimo("area_min_ilha_mm2")
        self.fe[ids[0]]["geom"] = [simplifica(p[0][0], .3)] + [b for b in p[0][1:] if area_de(b) >= lim]
        for k in ids[1:]:
            del self.fe[k]
        self._guardar("unir_massas", ids=ids)
        return dict(id=ids[0], m2=round(self._geo(ids[0]).area()))

    def _largura(self, k):
        """Largura típica de um polígono: duas vezes a área sobre o perímetro externo."""
        g = self._geo(k)
        return 2 * g.area() / max(1.0, comprimento(self.fe[k]["geom"][0]))

    def _aviso_minimo(self, k):
        f, g = self.fe[k], self._geo(k)
        toca = any(self._borda(q) < 2 for a in (f["geom"] if f["g"] != "p" else [[f["geom"]]]) for q in a)
        t, L, A = f["at"].get("tipo"), g.length(), g.area()
        if f["letra"] == "M" and not toca:
            b, lim = g.buffer(-self.minimo("largura_min_massa_mm") / 2, 6), self.minimo("largura_min_massa_mm")
            if b.isEmpty():
                return f"Em nenhum ponto chega a {lim:.0f} m de largura (0,8 mm): rio assim é só linha; lago ou açude assim sai."
        if f["letra"] == "I" and f["g"] == "a" and A < self.minimo("area_min_ilha_mm2") and not toca:
            return f'Menor que {self.minimo("area_min_ilha_mm2"):.0f} m² (4 mm²): vira ponto em finalizar().'
        if f["letra"] == "B":
            lim = self.minimo("dique_min_mm" if t == 2 else "barragem_min_mm")
            if f["g"] == "l" and L < lim:
                return f"Menor que {lim:.0f} m."
            if f["g"] == "a" and A < self.minimo("area_min_barragem_mm2"):
                return f'Menor que {self.minimo("area_min_barragem_mm2"):.0f} m² (12,5 mm²): desenhe como linha.'
        if f["letra"] == "E" and f["g"] == "l" and L < self.minimo("corredeira_min_mm" if t == 12 else "queda_min_mm"):
            return "Menor que o mínimo para linha: use ponto."
        if f["letra"] == "E" and f["g"] == "a" and t in (8, 14, 15, 16, 17, 18, 19) and A < self.minimo("area_min_ilha_mm2") and not toca:
            return "Menor que 4 mm²: rocha e recife viram ponto; banco de areia sai."
        return None

    # ============================================================ atributos
    def _atribui(self, k, novos, fonte, lote=False):
        """Grava os valores respeitando a prioridade: dado oficial, carta antiga do Exército, dado não oficial.

        Valor de fonte mais forte fica, e a divergência vai para o relatório. Vazio limpa em qualquer caso. lote=True (nomes de
        uma camada inteira): valor do banco, de origem desconhecida, só cede a dado oficial, e entre fontes iguais fica a primeira.
        """
        d, r = {a["nome"]: a for a in self._def(k)["atributos"]}, self._item(k)
        for n, v in novos.items():
            if n == "observacao":
                continue
            if n not in d:
                return dict(erro=f"{k}: a camada não tem o atributo {n}.", atributos=list(d))
            if d[n].get("valores") and str(v) not in d[n]["valores"]:
                return dict(erro=f"{k}: valor {v} fora do domínio de {n}.", valores=d[n]["valores"])
            if n == "regime" and v != N.REGIME:
                return dict(erro=f"{k}: o regime é sempre {N.REGIME} (desconhecido), por decisão do projeto; não informe outro valor.")
        for n, v in novos.items():
            if n == "observacao":
                r["observacao"] = v
                continue
            v = N.nome_proprio(v) if n == "nome" else v
            tem, de = r["at"].get(n), r["fonte"].get(n)
            if v is not None and tem is not None and de and str(tem) != str(v):
                a, b = N.nivel(de), N.nivel(fonte)
                if lote and de == "banco":
                    a = 2.5
                fica = a > b and (n == "nome" or b > 0) or lote and a == b and de != fonte
                mesmo = n == "nome" and N.chave(tem) == N.chave(v)
                if not mesmo and (fica or a > 0):
                    x = dict(id=k, atributo=n, ficou=tem if fica else v, fonte=de if fica else fonte, preterido=v if fica else tem, fonte_preterida=fonte if fica else de)
                    d = self.est.setdefault("divergencias", [])
                    if x not in d:
                        d.append(x)
                    if fica:
                        self._mantidos.append(x)
                if fica:
                    continue
            r["at"][n], r["fonte"][n] = v, fonte
        return None

    def divergencias(self):
        """Atributos em que as fontes discordam, com o que ficou pela ordem de prioridade."""
        return [x for x in self.est.get("divergencias", []) if self._item(x["id"]) and str(self._item(x["id"])["at"].get(x["atributo"])) == str(x["ficou"])]

    def atribuir(self, ids, fonte="imagem", **atributos):
        """Preenche atributos. fonte: "imagem", "mdt", "ana", "ibge", "dnit", "carta antiga", "osm", "pesquisa", "operador"... É o que o relatório vai citar.

        Prioridade: dado oficial (ANA, IBGE, DNIT), carta antiga do Exército, dado não oficial. Valor de fonte mais forte não é trocado:
        volta em "mantidos". "operador" vale mais que todas; use só quando o operador decidiu.
        """
        self._mantidos = []
        ids = ids if isinstance(ids, (list, tuple, set)) else [ids]
        for k in ids:
            if self._item(k) is None:
                return dict(erro=f"{k} não existe.")
            r = self._atribui(k, atributos, fonte)
            if r:
                return r
        self._guardar("atribuir", ids=list(ids), atributos=atributos, fonte=fonte)
        return dict(feicoes=len(ids), **(dict(mantidos=self._mantidos, aviso="Ficou o valor da fonte de maior prioridade.") if self._mantidos else {}))

    def justificar(self, ids, motivo):
        """Registra por que uma pendência da validação fica como está (ilha sem nome em nenhuma fonte, por exemplo)."""
        for k in ids if isinstance(ids, (list, tuple, set)) else [ids]:
            self.est["justificados"][str(k)] = motivo
        self._guardar("justificar", ids=ids, motivo=motivo)
        return dict(ok=True)

    def _faltando(self):
        """Feições com atributo a preencher."""
        out = {}
        for k in list(self.rede.arestas) + list(self.fe):
            r = self._item(k)
            f = [n for n, v in r["at"].items() if v == 9999]
            if f:
                out[k] = f
        return out

    def por_nome(self, nome):
        return [k for k in list(self.rede.arestas) + list(self.fe) if (self._item(k)["at"].get("nome") or "").lower() == nome.lower()]

    # =========================================================== nomes (ANA)
    def baixar_ana(self, servico=ANA, folga=500):
        """Baixa os rios da base ottocodificada da ANA na área. Se o servidor não responder, devolve o endereço para abrir no navegador."""
        u = self._consulta(servico, folga)
        try:
            t = busca(u).decode("utf-8")
            d = json.loads(t)
            if "features" not in d:
                raise ValueError(t[:200])
        except Exception as x:
            return dict(erro=f"O servidor da ANA não respondeu ({x}).", abra_no_navegador=u, depois="salve como .geojson e chame usar_ana(caminho)")
        with open(self._arq("ana.geojson"), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        return self.usar_ana(self._arq("ana.geojson"))

    def massas_ana(self, servico=ANA_MASSAS):
        """Lista as massas d'água da ANA na área (nome, natural ou artificial, ano da imagem) ao lado das suas. Só informa: use atribuir() e novo().

        sem_par: massa da ANA sem nenhuma nossa por cima; olhe com ver(centro=..., lado=400): pode ter secado, ser menor que o mínimo ou faltar.
        """
        u = self._consulta(servico, 0)
        try:
            t = busca(u).decode("utf-8")
            with open(self._arq("ana_massas.geojson"), "w", encoding="utf-8") as f:
                f.write(t)
            c = QgsVectorLayer(self._arq("ana_massas.geojson"), "ANA: massas d'água", "ogr")
            if not c.isValid():
                raise ValueError(t[:200])
        except Exception as x:
            return dict(erro=f"O servidor da ANA não respondeu ({x}).", abra_no_navegador=u)
        QgsProject.instance().addMapLayer(c)
        out, n, tr = [], c.fields().names(), self._tr(c.crs(), self.est["crs"])
        nossas = [(k, self._geo(k)) for k in self._massas()]
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(tr)
            g = g.makeValid().intersection(self._area())
            if g.isEmpty() or g.area() < 1:
                continue
            v = {k: limpo(f[k]) for k in ("nmriocomp", "nmoriginal", "nmalternat", "detipomass", "deversao") if k in n and limpo(f[k])}
            q = g.pointOnSurface().asPoint()
            out.append(dict(v, m2=round(g.area()), centro=(round(q.x()), round(q.y())), nossas=[k for k, m in nossas if m.intersection(g).area() > 50]))
        return dict(massas=out, sem_par=[x["centro"] for x in out if not x["nossas"]])

    def usar_ana(self, arquivo):
        """Abre um arquivo da base da ANA (geojson, shp, gpkg) e acha o campo do nome."""
        c = QgsVectorLayer(arquivo, "ANA: rios", "ogr")
        if not c.isValid():
            return dict(erro=f"Não consegui abrir {arquivo}.")
        QgsProject.instance().addMapLayer(c)
        n = c.fields().names()
        campo = next((x for a in ("noriocomp", "nm_rio", "norio", "nome", "nooriginal") for x in n if x.lower() == a), None)
        self.est["fontes"].update(ana=c.id(), ana_arquivo=os.path.abspath(arquivo))
        self._guardar("usar_ana", arquivo=os.path.basename(arquivo))
        cont = collections.Counter(str(limpo(f[campo]) or "sem nome") for f in c.getFeatures()) if campo else {}
        return dict(camada=c.id(), feicoes=c.featureCount(), campo_nome=campo, nomes=dict(cont.most_common(40)), campos=n, proximo="nomes_da_fonte(camada, campo)")

    def nomes_da_fonte(self, camada, campo, fonte=None, distancia=150.0):
        """Passa o nome do rio para os trechos que correm junto da linha da fonte. A geometria da fonte não é copiada: ela é de escala menor.

        fonte: "ana", "ibge", "carta antiga"...; só pode faltar se a camada for a da ANA. A ordem das chamadas não importa: vale a
        prioridade das fontes, e o que diverge volta em "divergencias". Camada do OpenStreetMap é recusada. Carta antiga em imagem: olhe com ver(base="camada") e use atribuir(nome=...).
        """
        c = self._camada(camada)
        if e_osm(c) or fonte and re.search(r"(?<![a-z])osm(?![a-z])|openstreetmap", fonte, re.I):
            return dict(erro=SO_CONSULTA)
        if not fonte:
            if c.id() != self.est["fontes"].get("ana") and campo.lower() != "noriocomp":
                return dict(erro='Diga a fonte: "ibge", "carta antiga"... Ela define a prioridade do nome.')
            fonte = "ana"
        self._mantidos = []
        antes_d = len(self.est.get("divergencias", []))
        L = [(p, n) for p, n, _ in self._linhas_fonte(camada, campo) if n]
        feitos, duvida = self._nome_por_perto(L, {e: self.rede.pts(e) for e in self.rede.arestas}, distancia)
        # um rio não muda de nome num pedaço: completa buracos entre trechos com o mesmo nome
        g = self.rede.liga()
        mudou = True
        while mudou:
            mudou = False
            for e, r in self.rede.arestas.items():
                if e in feitos:
                    continue
                antes = {feitos.get(i) for i, k in g[r["a"]] if k == "b"} - {None}
                depois = {feitos.get(i) for i, k in g[r["b"]] if k == "a"} - {None}
                if antes & depois:
                    feitos[e] = (antes & depois).pop()
                    mudou = True
        for e, n in feitos.items():
            self._atribui(e, dict(nome=n), fonte, lote=True)
        self._guardar("nomes_da_fonte", camada=c.name(), fonte=fonte, trechos=len(feitos))
        achados = {n for n in feitos.values()}
        area = self._area()
        faltou = sorted({n for p, n in L if n not in achados and linha(p).intersects(area)})
        return dict(trechos=len(feitos), mantidos=len(self._mantidos), divergencias=self.est.get("divergencias", [])[antes_d:], nomes={n: [e for e, x in feitos.items() if x == n] for n in sorted(achados)}, duvida=duvida, nomes_sem_trecho=faltou)

    # =============================================================== curvas
    def usar_curvas(self, camada="elemnat_curva_nivel_l", campo="cota"):
        """Usa curvas de nível já carregadas (do banco ou outra camada). Elas não são alteradas nem regravadas."""
        c = self._camada(camada)
        t, area, self.cn = self._tr(c.crs(), self.est["crs"]), self._area(), []
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if g.intersects(area):
                self.cn += [dict(cota=int(round(float(f[campo]))), pts=p) for p in partes_linha(g)]
        if not self.cn:
            return dict(erro="Nenhuma curva na área.")
        self.est["fontes"]["curvas"] = "banco"
        self._salva_curvas("usar_curvas", camada=c.name())
        return dict(curvas=len(self.cn), cotas=[min(x["cota"] for x in self.cn), max(x["cota"] for x in self.cn)])

    def _salva_curvas(self, acao, **d):
        with open(self._arq("curvas.json"), "w", encoding="utf-8") as f:
            json.dump(self.cn, f)
        self._guardar(acao, curvas=len(self.cn), **d)

    def _massas(self, com_fluxo=None):
        return [k for k, f in self.fe.items() if f["letra"] == "M" and (com_fluxo is None or (f["at"].get("tipo") in COM_FLUXO) == com_fluxo)]

    def tracar_curvas(self, equidistancia=None, condicionar=True, minimo_m=None, substituir=False):
        """Curvas de nível do MDT, já coerentes com a hidrografia: o MDT é cavado ao longo dos trechos e aplainado na água, só em volta deles.

        Rode depois de fechar a hidrografia. Anel fechado menor que minimo_m (padrão 8 mm na carta) sai, por ser ruído do MDT.
        substituir: só com True as curvas que já estavam no banco são trocadas pelas novas na gravação.
        """
        cam, dentro = "elemnat_curva_nivel_l", []
        if self.est["fontes"].get("curvas") == "banco" and cam in self.est["destino"]:
            c = self._camada(self.est["destino"][cam])
            t = self._tr(c.crs(), self.est["crs"])
            dentro = [str(f["id"]) for f in c.getFeatures() if self._toca(f, t, self._area())]
            if dentro and not substituir:
                return dict(erro=f"O banco já tem {len(dentro)} curvas na área. Para trocá-las, chame com substituir=True.")
        eq = equidistancia or self.par["equidistancia_m"]["valor"] * max(1, self.escala // 25000)
        minimo_m = 8 * self.escala / 1000 if minimo_m is None else minimo_m
        g, z = self.grade, self.grade.z
        z = T.suaviza(z, 2)
        gg = T.Grade.__new__(T.Grade)
        gg.z, gg.gt, gg.wkt, gg.cel = z, g.gt, g.wkt, g.cel
        if condicionar and self.rede.arestas:
            ma = [(self._mascara([self._geo(k)], g.gt, z.shape), k in self._massas(True)) for k in self._massas()]
            z = T.condicionar(gg, self._cursos(), ma)
        agua = QgsGeometry.unaryUnion([self._geo(k) for k in self._massas()]) if self._massas() else None
        area, tira, self.cn = self._area(), 0, []
        for cota, p in T.curvas(gg, z, eq):
            if math.dist(p[0], p[-1]) < 1e-6 and comprimento(p) < minimo_m:
                tira += 1
                continue
            for q in partes_linha(linha(T.alisa(p, 2)).intersection(area)):
                self.cn.append(dict(cota=cota, pts=simplifica(q, self.par["simplificacao_m"]["valor"])))
        for c in self.cn:
            c["dentro"] = bool(agua and agua.intersection(linha(c["pts"])).length() > .5 * comprimento(c["pts"]))
            c["depressao"] = False
            if len(c["pts"]) > 3 and math.dist(c["pts"][0], c["pts"][-1]) < 1e-6:
                m = poligono([c["pts"]]).pointOnSurface().asPoint()
                c["depressao"] = bool(self.grade.cota([(m.x(), m.y())])[0] < c["cota"] - .5)
        if dentro:
            self.est["exclui_ids"][cam] = dentro
        self.est["fontes"]["curvas"] = "mdt" + (" ajustado à drenagem" if condicionar else "")
        self._salva_curvas("tracar_curvas", equidistancia=eq, condicionar=condicionar)
        return dict(curvas=len(self.cn), cotas=sorted({c["cota"] for c in self.cn}), aneis_retirados=tira)

    # =============================================================== rede
    def _cursos(self):
        """Linhas contínuas de montante para jusante: em cada confluência segue o trecho com mais rede a montante."""
        g, acima = self.rede.liga(), self._a_montante()
        usado, out = set(), []
        for e in sorted(self.rede.arestas, key=lambda e: -acima[e]):
            if e in usado:
                continue
            c, x = [e], e
            usado.add(e)
            while True:  # sobe
                l = [i for i, k in g[self.rede.arestas[x]["a"]] if k == "b" and i not in usado]
                if not l:
                    break
                x = max(l, key=lambda i: acima[i])
                usado.add(x)
                c.insert(0, x)
            x = e
            while True:  # desce até encontrar outro curso
                l = [i for i, k in g[self.rede.arestas[x]["b"]] if k == "a" and i not in usado]
                if not l:
                    break
                x = max(l, key=lambda i: acima[i])
                usado.add(x)
                c.append(x)
            p = []
            for i in c:
                p += self.rede.pts(i) if not p else self.rede.pts(i)[1:]
            out.append(p)
        return out

    def _a_montante(self):
        """Metros de rede a montante de cada trecho, incluindo ele."""
        g, m = self.rede.liga(), {}
        L = {e: comprimento(self.rede.pts(e)) for e in self.rede.arestas}
        for e in self.rede.arestas:
            visto, fila = {e}, [e]
            while fila:
                for i, k in g[self.rede.arestas[fila.pop()]["a"]]:
                    if k == "b" and i not in visto:
                        visto.add(i)
                        fila.append(i)
            m[e] = sum(L[i] for i in visto)
        return m

    def _corta(self, geom, marca=None):
        """Divide todos os trechos no contorno do polígono."""
        b = QgsGeometry(geom.constGet().boundary())
        for e in list(self.rede.arestas):
            x = linha(self.rede.pts(e)).intersection(b)
            if x.isEmpty():
                continue
            pts = [q for q in (x.asMultiPoint() if x.type() == QgsWkbTypes.GeometryType.PointGeometry and x.isMultipart() else [x.asPoint()] if x.type() == QgsWkbTypes.GeometryType.PointGeometry else [])]
            es = [e]
            for q in pts:
                q = (q.x(), q.y())
                m = min(es, key=lambda i: projeta(q, self.rede.pts(i))[0])
                n, novos = self.rede.divide(m, q)
                es += [i for i in novos if i not in es]

    def eixos(self, ids=None):
        """Dentro de cada massa d'água com fluxo, refaz a drenagem pelo meio: um trecho principal, da entrada maior à saída, e os afluentes até ele."""
        feito = {}
        for k in ids or self._massas(True):
            r = self._eixo(k)
            feito[k] = r
        self._guardar("eixos", massas=list(feito))
        return feito

    def _eixo(self, k):
        P = self._geo(k)
        # ponta de jusante que parou perto da margem entra na água
        g = self.rede.liga()
        solta = [n for n, l in g.items() if len(l) == 1 and l[0][1] == "b" and not P.contains(QgsGeometry.fromPointXY(QgsPointXY(*self.rede.nos[n])))
                 and P.distance(QgsGeometry.fromPointXY(QgsPointXY(*self.rede.nos[n]))) < 60 and self._borda(self.rede.nos[n]) > 1]
        dentro = P.buffer(-3, 4)
        for n in solta:
            q = (dentro if not dentro.isEmpty() else P).nearestPoint(QgsGeometry.fromPointXY(QgsPointXY(*self.rede.nos[n]))).asPoint()
            e = g[n][0][0]
            self.rede.arestas[e]["meio"].append(self.rede.nos[n])
            self.rede.nos[n] = (q.x(), q.y())
        cheia = poligono([self.fe[k]["geom"][0]])  # com as ilhas: linha que passava por cima delas também sai
        self._corta(cheia)
        acima = self._a_montante()
        eng = QgsGeometry.createGeometryEngine(cheia.constGet())
        eng.prepareGeometry()

        def esta(e):
            p = self.rede.pts(e)
            m = QgsGeometry.fromPointXY(QgsPointXY(*ponto_em(p, comprimento(p) / 2)[0]))
            return eng.contains(m.constGet())
        ins = {e for e in self.rede.arestas if esta(e)}
        if not ins:
            return "nenhum trecho passa por ela"
        dela = {self.rede.arestas[e][x] for e in ins for x in "ab"}  # atalho por terra entre dois pontos da mesma água
        ins |= {e for e, r in self.rede.arestas.items() if r["a"] in dela and r["b"] in dela and comprimento(self.rede.pts(e)) < 300}
        g = self.rede.liga()
        entra, sai = {}, {}
        nos = {self.rede.arestas[e][x] for e in ins for x in "ab"}
        # trecho que começa na margem, sem ninguém chegando: é outra saída desta água
        nos |= {n for n, l in g.items() if len(l) == 1 and l[0][1] == "a" and P.distance(QgsGeometry.fromPointXY(QgsPointXY(*self.rede.nos[n]))) < 3 and self._borda(self.rede.nos[n]) > 3}
        for n in nos:
            fora = [(i, x) for i, x in g[n] if i not in ins]
            de, para = [i for i, x in fora if x == "b"], [i for i, x in fora if x == "a"]
            if para:
                sai[n] = max(acima[i] for i in para)
            elif de:
                entra[n] = max(acima[i] for i in de)
            elif len(g[n]) == 1:  # cortado na moldura
                e, x = g[n][0]
                if self._borda(self.rede.nos[n]) < 3 or not self._dentro(self.rede.nos[n]):
                    if x == "a":
                        entra[n] = 1e9 if self.fe[k]["at"].get("tipo") != 11 else 1
                    else:
                        sai[n] = 1e9
        if not sai:  # represa sem trecho depois: o fim é a foz mais baixa
            l = [n for n in nos if not any(x == "a" for _, x in g[n])]
            if l:
                sai[max(l, key=lambda n: max(acima[i] for i, _ in g[n]))] = 0
        if not entra or not sai:
            return "faltou entrada ou saída; desenhe o eixo à mão"
        fim = max(sai, key=lambda n: sai[n])
        base = self.rede.arestas[max(ins, key=lambda e: acima[e])]
        at = {n: v for n, v in base["at"].items()}
        guarda = {n: self.rede.nos[n] for n in list(entra) + list(sai)}
        for e in ins:
            del self.rede.arestas[e]
        b = P.boundingBox().buffered(10)
        mpp = max(1.5, math.sqrt(b.width() * b.height() / 250000))
        gt = (b.xMinimum(), mpp, 0, b.yMaximum(), 0, -mpp)
        forma = (int(b.height() / mpp) + 1, int(b.width() / mpp) + 1)
        livre = P  # a ilha desenhada à mão só vira furo em finalizar(); o eixo já tem de contornar
        for f in self.fe.values():
            if f["letra"] == "I" and f["g"] == "a":
                livre = livre.difference(poligono(f["geom"]))
        m = self._mascara([livre], gt, forma)
        r = gdal.GetDriverByName("MEM").Create("", forma[1], forma[0], 1, gdal.GDT_Byte)
        r.GetRasterBand(1).WriteArray((~m).astype(np.uint8))
        d = gdal.GetDriverByName("MEM").Create("", forma[1], forma[0], 1, gdal.GDT_Float32)
        gdal.ComputeProximity(r.GetRasterBand(1), d.GetRasterBand(1), ["VALUES=1"])
        dist = d.GetRasterBand(1).ReadAsArray()
        dist = np.where(dist < 0, 0, dist) * mpp
        custo = 1 + (30 / (dist + 2)) ** 1.5

        def lc(p):
            return min(forma[0] - 1, max(0, int((gt[3] - p[1]) / mpp))), min(forma[1] - 1, max(0, int((p[0] - gt[0]) / mpp)))
        ok = m.copy()
        for p in guarda.values():
            l, c = lc(p)
            ok[max(0, l - 3):l + 4, max(0, c - 3):c + 4] = True
        eixo, novos, falhou = set(), [], 0
        for n in sorted(entra, key=lambda n: -entra[n]) + sorted((n for n in sai if n != fim), key=lambda n: -sai[n]):
            alvo = eixo or {lc(guarda[fim])}
            t = V.caminho(custo, lc(guarda[n]), alvo, ok)
            if not t or len(t) < 2:
                falhou += 1
                continue
            p = [(gt[0] + (c + .5) * mpp, gt[3] - (l + .5) * mpp) for l, c in t]
            p = self._suave([guarda[n]] + p[1:], max(6, min(25, len(p) // 6)))
            if not eixo:
                p[-1] = guarda[fim]
                b2 = fim
            else:
                b2 = self.rede.conecta(p[-1], max(12.0, 6 * mpp))
            if n not in self.rede.nos:
                self.rede.nos[n] = guarda[n]
            if b2 is None or b2 == n:
                falhou += 1
                continue
            self.rede.nos.setdefault(b2, p[-1])
            principal = not eixo
            ligados = [r for r in self.rede.arestas.values() if n == r["b"]]
            a2 = dict(at, situacao_em_poligono=2 if principal else 3)
            if ligados and not principal:
                a2.update({x: ligados[0]["at"].get(x) for x in ("nome", "tipo")})
            if n == fim or (n in sai and n not in entra):  # outra saída (tomada d'água, vertedouro): corre do eixo para ela
                n, b2, p = b2, n, p[::-1]
            novos.append(self.rede.nova_aresta(n, b2, p[1:-1], a2, dict((ligados[0] if ligados else base)["fonte"], situacao_em_poligono="regra"), origem="eixo", visto=True, massa=k))
            eixo |= set(t)
        return dict(trechos=novos, afluentes=len(novos) - 1, falhas=falhou)

    def _recorta(self, area):
        """Corta na moldura."""
        r = self.rede
        for e in list(r.arestas):
            g = linha(r.pts(e))
            if area.contains(g):
                continue
            a = r.arestas.pop(e)
            for p in partes_linha(g.intersection(area)):
                if comprimento(p) < 1:
                    continue
                s = [next((a[k] for k in "ab" if math.dist(q, r.nos[a[k]]) < .01), None) for q in (p[0], p[-1])]
                r.nova_aresta(s[0] or r.novo_no(p[0]), s[1] or r.novo_no(p[-1]), p[1:-1], a["at"], a["fonte"],
                              **{k: v for k, v in a.items() if k not in ("a", "b", "meio", "at", "fonte")})

    def sentido(self):
        """Confere o fluxo pelo MDT e pela rede e inverte o trecho isolado que só pode estar ao contrário. Devolve o que sobrou em dúvida."""
        g, inv, duv = self.rede.liga(), [], []
        for e, r in self.rede.arestas.items():
            if r.get("massa"):
                continue
            p = self.rede.pts(e)
            z = self.grade.cota([p[0], p[-1]])
            sobe = float(z[1] - z[0])
            sem_saida = not any(k == "a" for i, k in g[r["b"]] if i != e)
            if sobe > 2:
                if len(g[r["b"]]) == 1 and any(k == "a" for i, k in g[r["a"]] if i != e):
                    inv.append(e)
                else:
                    duv.append(dict(id=e, sobe_m=round(sobe, 1)))
            elif sem_saida and len(g[r["b"]]) > 1:
                duv.append(dict(id=e, motivo="chega num nó de onde nada sai"))
        for e in inv:
            self.rede.inverte(e)
        self._guardar("sentido", invertidos=inv)
        return dict(invertidos=inv, duvida=duv)

    def _apara(self, folga=80.0):
        """Afluente que cruza o curso logo antes do fim: passa a terminar no primeiro cruzamento, com nó."""
        for _ in range(60):
            melhor = None
            for a, b, q in self.rede.cruzamentos_sem_no():
                for e, o in ((a, b), (b, a)):
                    p = self.rede.pts(e)
                    s, L = projeta(q, p)[1], comprimento(p)
                    if s > 20 and L - s < folga and (melhor is None or L - s > melhor[0]):
                        melhor = (L - s, e, o, q, s, p)
            if not melhor:
                return
            _, e, o, q, s, p = melhor
            n = self.rede.divide(o, q)[0]
            self.rede.arestas[e]["meio"] = recorta(p, 0, s)[1:-1]
            self.rede.arestas[e]["b"] = n
            self.rede.limpa_nos()

    def _pontas(self):
        """Pontas soltas que não tocam a moldura nem uma massa d'água: (nó, trecho, ponta, metros)."""
        agua = QgsGeometry.unaryUnion([self._geo(k) for k in self._massas()]) if self._massas() else None
        out, g = [], self.rede.liga()

        def ate_encontro(e):
            """Comprimento desde a nascente até a primeira confluência: mudança de atributo no caminho não encurta o curso."""
            t, vis = 0, set()
            while e not in vis:
                vis.add(e)
                t += comprimento(self.rede.pts(e))
                l = g[self.rede.arestas[e]["b"]]
                if len(l) != 2:
                    break
                e = next((i for i, k in l if k == "a"), e)
            return t
        for n, l in g.items():
            if len(l) == 1:
                q = QgsGeometry.fromPointXY(QgsPointXY(*self.rede.nos[n]))
                if self._borda(self.rede.nos[n]) > 2 and self._dentro(self.rede.nos[n]) and not (agua and agua.distance(q) < 2):
                    out.append((n, l[0][0], l[0][1], ate_encontro(l[0][0]) if l[0][1] == "a" else comprimento(self.rede.pts(l[0][0]))))
        return out

    def _unir(self):
        nomes = [a["nome"] for a in self.modelo["camadas"]["elemnat_trecho_drenagem_l"]["atributos"] if a["nome"] not in ("ordem_strahler", "largura")]
        return self.rede.une_seguidos(nomes)

    def _fixa_regime(self):
        """Regime sempre desconhecido, também no que veio do banco. Devolve quantas feições mudaram."""
        n = 0
        for r in list(self.rede.arestas.values()) + list(self.fe.values()):
            if "regime" in r["at"] and r["at"]["regime"] != N.REGIME:
                r["at"]["regime"], r["fonte"]["regime"] = N.REGIME, "decisão do projeto"
                n += 1
        return n

    def finalizar(self, manter=()):
        """Fecha a geometria: corta na moldura, tira nascente menor que 10 mm (250 m), transforma ilha pequena em ponto, fura a massa nas ilhas,
        marca a situação em polígono, simplifica e calcula a ordem de Strahler. Pode rodar de novo a qualquer hora."""
        area, lim, saem, manter = self._area(), self.minimo("ponta_solta_min_mm"), [], set(manter)
        self._fixa_regime()
        self._apara()
        self._recorta(area)
        for k in list(self.fe):
            f = self.fe[k]
            if f["g"] == "p":
                if not self._dentro(f["geom"]):
                    del self.fe[k]
                continue
            g = self._geo(k).intersection(area)
            p = partes_linha(g) if f["g"] == "l" else sorted(partes_area(g), key=lambda a: -area_de(a[0]))
            if not p:
                del self.fe[k]
                continue
            f["geom"] = [p[0]] if f["g"] == "l" else p[0]
            for q in p[1:]:
                if f["g"] == "a" and area_de(q[0]) < 50:
                    continue
                self.fe[f"{f['letra']}{self.prox}"] = dict(json.loads(json.dumps(f)), geom=[q] if f["g"] == "l" else q)
                self.prox += 1
        while True:
            self._unir()
            v = [(e, c) for n, e, k, c in self._pontas() if k == "a" and c < lim and e not in manter]
            if not v:
                break
            for e, c in v:
                r = self.rede.arestas.get(e)
                if r:
                    q = self.rede.nos[r["a"]]
                    self.est["excluidas"].append(dict(id=e, nome=r["at"].get("nome"), origem=r.get("origem"), m=round(c), centro=(round(q[0]), round(q[1])), pts=[[round(x, 1), round(y, 1)] for x, y in self.rede.pts(e)],
                                                      motivo=f"nascente menor que {lim:.0f} m (ET-ADGV 3.0, Tabela 1)"))
                    del self.rede.arestas[e]
                    saem.append(e)
            self.rede.limpa_nos()
        lm = self.minimo("area_min_ilha_mm2")
        ponto = []
        for k, f in list(self.fe.items()):
            if f["letra"] == "I" and f["g"] == "a" and self._geo(k).area() < lm and all(self._borda(q) > 2 for q in f["geom"][0]):
                q = self._geo(k).pointOnSurface().asPoint()
                f.update(g="p", geom=(q.x(), q.y()))
                f["at"] = {n: f["at"].get(n, v) for n, v in N.padrao(self.modelo["camadas"]["elemnat_ilha_p"]).items()}
                ponto.append(k)
        ilhas = [self._geo(k) for k, f in self.fe.items() if f["letra"] == "I" and f["g"] == "a"]
        for k in self._massas():
            g = poligono([self.fe[k]["geom"][0]])
            for i in ilhas:
                if g.intersects(i):
                    g = g.difference(i)
            p = partes_area(g)
            if p:
                self.fe[k]["geom"] = max(p, key=lambda a: area_de(a[0]))
        for k in self._massas():
            self._corta(self._geo(k))
        eng = [(k, self._geo(k)) for k in self._massas()]
        for e, r in self.rede.arestas.items():
            p = self.rede.pts(e)
            c = QgsGeometry.fromPointXY(QgsPointXY(*ponto_em(p, comprimento(p) / 2)[0]))
            k = next((k for k, g in eng if g.contains(c)), None)
            s = r["at"].get("situacao_em_poligono")
            r["at"]["situacao_em_poligono"] = 1 if k is None else s if s in (2, 3, 4) else 2
            r["fonte"]["situacao_em_poligono"] = "regra"
            r["massa"] = k
        self._unir()
        self.rede.remove_minimas(self.minimo("raio_topologia_mm"))
        for e, r in self.rede.arestas.items():
            r["meio"] = simplifica(self.rede.pts(e), self.par["simplificacao_m"]["valor"])[1:-1]
        self.rede.tira_vertices_duplos()
        if self.est["modelo"] == "2.0":
            self._ordem()
        self._guardar("finalizar", nascentes_curtas=len(saem), ilhas_em_ponto=ponto)
        return dict(trechos=len(self.rede.arestas), nascentes_curtas_retiradas=saem, ilhas_que_viraram_ponto=ponto)

    def _ordem(self):
        g, o = self.rede.liga(), {}

        def f(e, pilha=()):
            if e in o:
                return o[e]
            l = [f(i, pilha + (e,)) for i, k in g[self.rede.arestas[e]["a"]] if k == "b" and i not in pilha and i != e]
            m = max(l) if l else 0
            o[e] = 1 if not l else m + 1 if l.count(m) > 1 else m
            return o[e]
        for e, r in self.rede.arestas.items():
            r["at"]["ordem_strahler"], r["fonte"]["ordem_strahler"] = f(e), "calculada na área"

    # ========================================================== coerência
    def coerencia(self):
        """Compara a drenagem com o MDT original, com as curvas e com a mata ciliar. Cada item é para olhar, não é erro certo."""
        out, g = [], self.grade
        sob, tal = self.par["subida_max_m"]["valor"], self.par["talvegue_max_m"]["valor"]
        fora_t = tot = 0
        for e, r in self.rede.arestas.items():
            p = self.rede.pts(e)
            L = comprimento(p)
            am = [ponto_em(p, s) for s in np.linspace(0, L, max(3, int(L / 25) + 1))]
            z = g.cota([q for q, _ in am])
            d = z - np.minimum.accumulate(z)
            if not r.get("massa") and np.nanmax(d) > sob:
                q = am[int(np.nanargmax(d))][0]
                out.append(dict(id=e, tipo="sobe no sentido do fluxo", m=round(float(np.nanmax(d)), 1), centro=(round(q[0]), round(q[1]))))
            if r.get("massa"):
                continue
            pior, seq = None, 0
            for (q, a), zz in zip(am, z):
                o = np.arange(-120, 121, 10.0)
                s = g.cota(np.stack([q[0] - np.sin(a) * o, q[1] + np.cos(a) * o], 1))
                perto = np.abs(o) <= tal
                tot += 1
                dz = float(np.nanmin(s[perto]) - np.nanmin(s))
                if dz > 2.5 and float(zz - np.nanmin(s)) > 4:
                    fora_t += 1
                    seq += 1
                    if seq >= 3 and (pior is None or dz > pior[0]):
                        pior = (dz, q)
                else:
                    seq = 0
            if pior:
                out.append(dict(id=e, tipo=f"longe do fundo do vale (mais de {tal:.0f} m)", m=round(pior[0], 1), centro=(round(pior[1][0]), round(pior[1][1]))))
        cruz = collections.Counter()
        if self.cn:
            for i, c in enumerate(self._cursos()):
                G, pos, cot = linha(c), [], []
                cx = G.boundingBox()
                for k in self.cn:
                    l = linha(k["pts"])
                    if not l.boundingBox().intersects(cx):
                        continue
                    x = G.intersection(l)
                    if x.isEmpty():
                        continue
                    for q in (x.asMultiPoint() if x.isMultipart() and x.type().value == 0 else [x.asPoint()] if x.type().value == 0 else []):
                        pos.append((projeta((q.x(), q.y()), c)[1], k["cota"], (round(q.x()), round(q.y()))))
                pos.sort()
                vistas = collections.Counter(k for _, k, _ in pos)
                cruz["cruzamentos"] += len(pos)
                for k, n in vistas.items():
                    if n > 1:
                        cruz["repetidos"] += 1
                        q = [x for _, y, x in pos if y == k][1]
                        out.append(dict(id=min(self.rede.arestas, key=lambda e: projeta(q, self.rede.pts(e))[0]), tipo=f"cruza a curva {k} mais de uma vez", m=n, centro=q))
                cot = [k for _, k, _ in pos]
                if any(b > a for a, b in zip(cot, cot[1:])) and all(n == 1 for n in vistas.values()):
                    out.append(dict(id=None, tipo="curvas fora de ordem ao longo do curso", m=0, centro=pos[0][2]))
        # curva que atravessa lago
        for k in self._massas(False) if self.cn else []:
            G = self._geo(k)
            n = sum(1 for c in self.cn if not c.get("dentro") and G.intersection(linha(c["pts"])).length() > 15)
            if n:
                q = G.pointOnSurface().asPoint()
                out.append(dict(id=k, tipo="curva atravessa água parada", m=n, centro=(round(q.x()), round(q.y()))))
        ap = [a for a in self.apoio()["trechos"] if not self.rede.arestas[a["id"]].get("massa")]
        km = sum(a["m"] for a in ap) or 1
        self.est["coerencia"] = dict(fundo_do_vale_pct=round(100 * (1 - fora_t / max(1, tot)), 1), cruzamentos_curva=cruz["cruzamentos"], cruzamentos_repetidos=cruz["repetidos"],
                                     mata_na_linha=round(sum((a["mata"] or 0) * a["m"] for a in ap) / km), mata_a_80_m=round(sum((a["lados"] or 0) * a["m"] for a in ap) / km), itens=len(out))
        self._grava_estado()
        fs = [(QgsGeometry.fromPointXY(QgsPointXY(*x["centro"])), [x["tipo"], x["m"], x["id"]]) for x in out]
        self._memoria("Hidrografia: coerência", "Point", self.est["crs"], ["tipo", "valor", "id"], fs, "#ffb300", 2.5)
        return dict(resumo=self.est["coerencia"], itens=out)

    # ========================================================== validação
    def validar(self, camada=True):
        """Regras oficiais de atributação da DSG, domínios, geometria, mínimos e rede. Cria a camada de apontamentos no projeto."""
        erros, por = [], collections.defaultdict(list)
        for k in list(self.rede.arestas) + list(self.fe):
            por["elemnat_trecho_drenagem_l" if isinstance(k, int) else self._nome_camada(self.fe[k]["letra"], self.fe[k]["g"])].append(k)

        def ap(t, d, k, q=None):
            if q is None:
                c = self._geo(k).pointOnSurface().asPoint()
                q = (c.x(), c.y())
            erros.append(("justificado" if t in ("atributo", "rede", "minimo") and str(k) in self.est["justificados"] else t, d, k, q))
        for n, ks in por.items():
            d = self.modelo["camadas"][n]
            campos = self._campos(d)
            ctx = QgsExpressionContext()
            ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(None))
            ctx.setFields(campos)
            ex = [(r, QgsExpression(r["regra"])) for r in d["regras"] if r["atributo"] != "regime"]  # regime: vale a decisão do projeto
            for k in ks:
                a = self._item(k)["at"]
                f = QgsFeature(campos)
                for i, c in enumerate(campos):
                    f.setAttribute(i, a.get(c.name()) if a.get(c.name()) is not None else NULL)
                ctx.setFeature(f)
                ruim = set()
                for x in d["atributos"]:
                    v = a.get(x["nome"])
                    if x["obrigatorio"] and v is None or x.get("valores") and v is not None and str(v) not in x["valores"]:
                        ruim.add(x["nome"])
                        ap("atributo", f'{n}: {x["nome"]} ' + ("a preencher" if v in (None, 9999) else f"= {v}, fora do domínio"), k)
                if a.get("regime", N.REGIME) != N.REGIME and "regime" not in ruim:
                    ap("atributo", f"{n}: regime = {a['regime']}; deve ser {N.REGIME} (desconhecido): rode finalizar()", k)
                for r, x in ex:
                    if r["atributo"] not in ruim and x.evaluate(ctx) and not x.hasEvalError():
                        ap("incomum" if "incomum" in r["tipo_estilo"].lower() else "atributo", f'{n}: {r["descricao"]}', k)
        for k, f in self.fe.items():
            if f["g"] == "a" and not self._geo(k).isGeosValid():
                ap("geometria", "Polígono inválido", k, f["geom"][0][0])
            m = self._aviso_minimo(k)
            if m:
                ap("minimo", m, k)
        ms = self._massas()
        for i, a in enumerate(ms):
            for b in ms[i + 1:]:
                if self._geo(a).intersection(self._geo(b)).area() > 5:
                    ap("geometria", f"Massas d'água sobrepostas: {a} e {b}", a)
        for k, f in self.fe.items():
            if f["letra"] == "I" and f["g"] == "a" and any(self._geo(m).intersection(self._geo(k)).area() > 5 for m in ms):
                ap("geometria", "A massa d'água não tem furo na ilha: rode finalizar()", k)
        g, lim = self.rede.liga(), self.minimo("ponta_solta_min_mm")
        for e, r in self.rede.arestas.items():
            p = self.rede.pts(e)
            if not linha(p).isSimple():
                ap("geometria", "Trecho cruza a si mesmo", e)
        for a, b, q in self.rede.cruzamentos_sem_no():
            ap("rede", f"Trechos {a} e {b} se cruzam sem nó", a, q)
        fim = [f["geom"] for f in self.fe.values() if f["letra"] == "S"]
        for n, e, k, c in self._pontas():
            q = self.rede.nos[n]
            if k == "a" and c < lim:
                ap("rede", f"Nascente de {c:.0f} m (mínimo {lim:.0f} m)", e, q)
            elif k == "b" and not any(math.dist(q, s) < 30 for s in fim):
                ap("rede", "O curso acaba no meio do terreno: ligue, ou ponha sumidouro se a água some", e, q)
        for n, l in g.items():
            en, sa = [e for e, k in l if k == "b"], [e for e, k in l if k == "a"]
            if en and not sa and len(en) > 1:
                ap("rede", "Trechos chegam e nenhum sai: sentido do fluxo", en[0], self.rede.nos[n])
            if len(l) == 1 and en and self._borda(self.rede.nos[n]) > 2:
                q = self.rede.nos[n]
                d, o = min(((projeta(q, self.rede.pts(o))[0], o) for o in self.rede.arestas if o != en[0]), default=(1e9, None))
                if d < 60:
                    ap("rede", f"Ponta a {d:.0f} m do trecho {o}: use ligar()", en[0], q)
            nomes = {self.rede.arestas[e]["at"].get("nome") for e in en} & {self.rede.arestas[self._segue(e, g)]["at"].get("nome") for e in sa if self._segue(e, g)} - {None}
            for e in sa:
                r = self.rede.arestas[e]
                if nomes and r["at"].get("nome") not in nomes:
                    ap("rede", f'Falta o nome {" ou ".join(sorted(nomes))}: o curso tem esse nome antes e depois', e)
            if len(sa) > 1 and not en and self._borda(self.rede.nos[n]) > 2:
                ap("rede", "Trechos saem e nenhum chega: sentido do fluxo", sa[0], self.rede.nos[n])
        for k in self._massas(True):
            if not any(r.get("massa") == k for r in self.rede.arestas.values()):
                ap("rede", "Massa d'água com fluxo sem trecho de drenagem dentro: rode eixos() ou troque o tipo", k)
        for k in self._massas(False):
            if any(r.get("massa") == k for r in self.rede.arestas.values()):
                ap("rede", "Massa d'água sem fluxo com trecho de drenagem dentro: troque o tipo", k)
        lagos = QgsGeometry.unaryUnion([self._geo(k) for k in ms]) if ms else None
        for k, f in self.fe.items():
            if f["letra"] == "B" and (lagos is None or lagos.distance(self._geo(k)) > 25):
                ap("incomum", "Barragem longe de massa d'água: confirmar", k)
        if camada:
            self._memoria("Hidrografia: apontamentos", "Point", self.est["crs"], ["tipo", "descricao", "id"],
                          [(QgsGeometry.fromPointXY(QgsPointXY(*q)), [t, d, k]) for t, d, k, q in erros], "#ff0000", 2.5)
        c = collections.Counter((t, re.sub(r"\d+(?= m\b| e \d)", "n", d) if t in ("rede", "minimo") else d) for t, d, _, _ in erros)
        s = collections.Counter(t for t, _, _, _ in erros)
        return dict(erros=sum(v for t, v in s.items() if t not in ("incomum", "justificado")), incomuns=s["incomum"], justificados=s["justificado"],
                    resumo=[dict(tipo=t, descricao=d, n=n) for (t, d), n in c.most_common(30)],
                    exemplos=[dict(tipo=t, descricao=d, id=k, centro=(round(q[0]), round(q[1]))) for t, d, k, q in erros if t != "incomum"][:30],
                    nomes=sorted({self._item(k)["at"]["nome"] for k in list(self.rede.arestas) + list(self.fe) if self._item(k)["at"].get("nome")}))

    def _segue(self, e, g):
        """Trecho a jusante de e, se for um só."""
        l = [x for x, k in g[self.rede.arestas[e]["b"]] if k == "a"]
        return l[0] if len(l) == 1 else None

    def completude(self, camada=None, folga=80.0):
        """Compara cada rio da fonte (ANA, por padrão) e cada candidato retirado com o resultado: o que falta e por quê."""
        out = dict(retiradas=collections.Counter(), retiradas_m=collections.Counter())
        for x in self.est["excluidas"]:
            out["retiradas"][x["motivo"]] += 1
            out["retiradas_m"][x["motivo"]] += x.get("m") or 0
        out = {k: dict(v) for k, v in out.items()}
        fon = self.est["fontes"]
        if not camada and fon.get("ana") and not QgsProject.instance().mapLayer(fon["ana"]) and os.path.exists(fon.get("ana_arquivo", "")):
            self.usar_ana(fon["ana_arquivo"])  # a camada foi fechada no projeto
        if camada and e_osm(self._camada(camada)):
            return dict(erro=SO_CONSULTA)
        camada = camada or (fon.get("ana") if QgsProject.instance().mapLayer(fon.get("ana") or "") else None)
        if camada:
            nossa = QgsGeometry.unaryUnion([self._geo(e).buffer(folga, 6) for e in self.rede.arestas] + [self._geo(k).buffer(30, 6) for k in self._massas()])
            area, tot, faltam = self._area(), 0, []
            for p, _, f in self._linhas_fonte(camada):
                g = linha(p).intersection(area)
                if g.isEmpty():
                    continue
                tot += g.length()
                r = g.difference(nossa)
                if not r.isEmpty() and r.length() > 100:
                    q = r.pointOnSurface().asPoint()
                    faltam.append(dict(m=round(r.length()), fid=f.id(), centro=(round(q.x()), round(q.y()))))
            out["fonte"] = dict(metros=round(tot), sem_par_m=sum(x["m"] for x in faltam), faltam=sorted(faltam, key=lambda x: -x["m"]))
        out["so_na_imagem"] = [e for e, r in self.rede.arestas.items() if r.get("origem") == "agente"]
        return out

    # ============================================================ gravação
    def _saidas(self):
        """[(camada, geometria, atributos, chave)] de tudo o que vai para o banco."""
        dest, out = self.est["destino"], []
        for k in list(self.rede.arestas) + list(self.fe):
            n = "elemnat_trecho_drenagem_l" if isinstance(k, int) else self._nome_camada(self.fe[k]["letra"], self.fe[k]["g"])
            out.append((n, self._geo(k), self._item(k)["at"], k))
        # o banco de edição da DSG monta os polígonos com contorno e centroide: grava os dois quando as camadas existem
        bar = [self._geo(k).buffer(1, 4) for k, f in self.fe.items() if f["letra"] == "B"]
        for k in self._massas():
            f, g = self.fe[k], self._geo(k)
            if "delimitador_massa_dagua_l" in dest:
                for i, a in enumerate(f["geom"]):
                    b = linha(a)
                    for x in bar + [self._borda_g.buffer(.5, 4)]:
                        b = b.difference(x) if b.intersects(x) else b
                    for j, p in enumerate(partes_linha(b)):
                        if comprimento(p) > 1:
                            out.append(("delimitador_massa_dagua_l", linha(p), dict(limite_legal=97, limite_especial=2, em_litigio=2), f"{k}/d{i}.{j}"))
            if "centroide_massa_dagua_p" in dest:
                out.append(("centroide_massa_dagua_p", g.pointOnSurface(), {x: f["at"].get(x) for x in ("nome", "tipo", "regime")}, f"{k}/c"))
        for k, f in self.fe.items():
            if f["letra"] == "I" and f["g"] == "a" and "centroide_ilha_p" in dest:
                out.append(("centroide_ilha_p", self._geo(k).pointOnSurface(), {x: f["at"].get(x) for x in ("nome", "tipo")}, f"{k}/c"))
        if str(self.est["fontes"].get("curvas", "")).startswith("mdt"):
            eq = self.par["equidistancia_m"]["valor"] * max(1, self.escala // 25000)
            cs = sorted({c["cota"] for c in self.cn})
            eq = min((b - a for a, b in zip(cs, cs[1:])), default=eq)
            for i, c in enumerate(self.cn):
                out.append(("elemnat_curva_nivel_l", linha(c["pts"]), dict(cota=c["cota"], indice=1 if c["cota"] % (5 * eq) == 0 else 2, depressao=1 if c.get("depressao") else 2,
                                                                           dentro_massa_dagua=1 if c.get("dentro") else 2, visivel=1), f"c{i}"))
        return out

    def gravar(self, mesmo_com_pendencias=False, salvar=False):
        """Põe tudo nas camadas do banco. Por padrão deixa em edição, para o operador conferir e salvar. Regravar troca só o que o agente gravou."""
        if not self.est["destino"]:
            return dict(erro="Diga o banco em definir(banco=...) ou use criar_banco().")
        v, s, f = self.validar(), self.situacao(), self._faltando()
        pend = {k: x for k, x in dict(erros=v["erros"], janelas_por_ver=s["janelas_por_ver"], por_preencher=len(f)).items() if x}
        pend, rev = self._divide(pend)
        if pend and not mesmo_com_pendencias:
            return dict(erro="Há pendências; resolva ou chame com mesmo_com_pendencias=True e diga por quê.", pendencias=pend, para_o_revisor=rev)
        self._area()
        sai, cont, ids_novos = self._saidas(), collections.Counter(), collections.defaultdict(list)
        ids = self.est.setdefault("ids", {})
        falta = sorted({n for n, *_ in sai} - set(self.est["destino"]))
        por = collections.defaultdict(list)
        for x in sai:
            por[x[0]].append(x)
        for n in set(por) | set(self.est["exclui_ids"]) | set(self.est.get("gravadas") or {}):
            if n not in self.est["destino"]:
                continue
            c = self._camada(self.est["destino"][n])
            if not c.isEditable() and not c.startEditing():
                return dict(erro=f"A camada {n} não aceita edição.")
            c.beginEditCommand("Agente de hidrografia")
            velhos = set((self.est.get("gravadas") or {}).get(n, [])) | set(self.est["exclui_ids"].get(n, []))
            if velhos:
                c.deleteFeatures([q.id() for q in c.getFeatures(QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)) if str(q["id"]) in velhos])
            t, nomes, fs = self._tr(self.est["crs"], c.crs()), c.fields().names(), []
            for _, g, at, k in por.get(n, []):
                q = QgsFeature(c.fields())
                g = QgsGeometry(g)
                if g.type().value:
                    g.removeDuplicateNodes(0.05)
                g = self._na_moldura(g, c.crs(), t)
                if QgsWkbTypes.isMultiType(c.wkbType()):
                    g.convertToMultiType()
                q.setGeometry(g)
                for a, x in at.items():
                    if a in nomes:
                        q.setAttribute(a, x if x is not None else NULL)
                u = ids.get(str(k)) or str(uuid.uuid4())
                ids[str(k)] = u
                if isinstance(k, int) or k in self.fe:
                    self.est.setdefault("procedencia", {})[u] = {a: [at.get(a), o] for a, o in self._item(k)["fonte"].items()}
                q.setAttribute("id", u)
                if "geocodigo" in nomes:
                    q.setAttribute("geocodigo", (self._item(k) or {}).get("geocodigo") or u if isinstance(k, int) or k in self.fe else u)
                obs = (self._item(k) or {}).get("observacao") if isinstance(k, int) or k in self.fe else None
                if obs and "observacao" in nomes:
                    q.setAttribute("observacao", obs[:255])
                fs.append(q)
                ids_novos[n].append(u)
            if fs and not c.addFeatures(fs):
                c.destroyEditCommand()
                return dict(erro=f"O QGIS recusou as feições em {n}.")
            c.endEditCommand()
            cont[n] = len(fs)
        self.est.update(gravadas=dict(ids_novos), exclui_ids={})
        rot = self.rotinas_dsgtools()
        self._poe_duvidas()
        if salvar:
            for n in self.est["destino"]:
                c = self._camada(self.est["destino"][n])
                if c.isEditable() and not c.commitChanges():
                    return dict(erro=f"Falha ao salvar {n}.", detalhe=c.commitErrors())
        self._guardar("gravar", feicoes=dict(cont), salvo=salvar, pendencias=pend)
        return dict(feicoes=dict(cont), salvo=salvar, pendencias=pend, para_o_revisor=rev, dsgtools=rot, camadas_ausentes=falta, relatorio=self._conta_ao_revisor(self.relatorio()["arquivo"]),
                    **(dict(aviso=self._aviso_teste()) if self._aviso_teste() else {}))

    def rotinas_dsgtools(self, corrigir=True):
        """Roda nas camadas do banco, dentro da área, as duas rotinas finais do DSGTools e corrige o que elas acusam.

        Geometria inválida e vértice repetido; vértice não compartilhado, nas interseções e nos segmentos em comum. As curvas de nível
        só entram na primeira. gravar() já chama esta função. O que sobrar em "onde" é para olhar, corrigir à mão e gravar de novo.
        """
        if not R.disponivel():
            self.est["dsgtools"] = dict(aviso=R.FALTA)
            self._grava_estado()
            return self.est["dsgtools"]
        cams = [self._camada(i) for i in self.est["destino"].values()]
        try:
            r = R.Rotinas(cams, lambda c: self._em(c.crs())).tudo(corrigir)
        except Exception as x:
            r = dict(aviso=f"O DSGTools parou: {str(x).strip().splitlines()[-1][:300] if str(x).strip() else type(x).__name__}. As rotinas finais não terminaram.")
        if corrigir:
            self._ids_repetidos(cams)
        self.est["dsgtools"] = r
        self._guardar("rotinas_dsgtools", **{k: v for k, v in r.items() if k != "onde"})
        return r

    def _em(self, crs):
        g = QgsGeometry.fromWkt(self.est["area"]).densifyByDistance(0.0005)
        g.transform(self._tr(GEO, crs))
        return g

    def _ids_repetidos(self, cams):
        """A correção do DSGTools pode partir uma feição em duas com o mesmo id: a segunda ganha outro e fica na conta do agente."""
        for c in cams:
            i, meus, vistos = c.fields().indexOf("id"), (self.est.get("gravadas") or {}).get(c.name(), []), set()
            for f in sorted(c.getFeatures(QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)), key=lambda f: -f.id()) if i >= 0 and c.isEditable() else ():
                u = str(limpo(f["id"]) or "")
                if u in vistos and u in meus:
                    novo = str(uuid.uuid4())
                    c.changeAttributeValue(f.id(), i, novo)
                    meus.append(novo)
                vistos.add(u)

    def _na_moldura(self, g, crs, t):
        """Transforma e põe na linha exata da moldura os vértices que foram cortados nela."""
        perto = [i for i, q in enumerate(g.vertices()) if self._borda((q.x(), q.y())) < .05]
        g.transform(t)
        if perto:
            b = QgsGeometry.fromWkt(self.est["area"])
            b.transform(self._tr(GEO, crs))
            b = QgsGeometry(b.constGet().boundary())
            for i in perto:
                q = b.nearestPoint(QgsGeometry.fromPointXY(QgsPointXY(g.vertexAt(i)))).asPoint()
                g.moveVertex(q.x(), q.y(), i)
        return g

    # ============================================================= corretor
    def carregar_do_destino(self):
        """Modo corretor: traz do banco as feições da área, para corrigir com as mesmas ferramentas."""
        self.est["so_flags"] = True
        area = self._area()
        self.rede, self.fe, self.prox, ids, exc = Rede(), {}, 1, {}, {}
        for n, cid in self.est["destino"].items():
            d, c = self.modelo["camadas"].get(n), self._camada(cid)
            if not d or not d["letra"]:
                if d and d["geom"] in "lp":  # contorno e centroide são refeitos a partir do polígono
                    if "cobter_massa_dagua_a" in self.est["destino"]:
                        t = self._tr(c.crs(), self.est["crs"])
                        exc[n] = [str(f["id"]) for f in c.getFeatures() if self._toca(f, t, area)]
                continue
            t = self._tr(c.crs(), self.est["crs"])
            if d["letra"] == "C":
                continue
            for f in c.getFeatures():
                g = QgsGeometry(f.geometry())
                g.transform(t)
                if g.isEmpty() or not g.intersects(area):
                    continue
                at = {a["nome"]: limpo(f[a["nome"]]) for a in d["atributos"]}
                extra = dict(origem="banco", visto=False)
                for x in ("geocodigo", "observacao"):
                    if x in c.fields().names() and limpo(f[x]):
                        extra[x] = f[x]
                exc.setdefault(n, []).append(str(f["id"]))
                de = self.est.get("procedencia", {}).get(str(f["id"]), {})  # gravado por esta pasta e não mexido depois: a fonte continua conhecida
                fonte = {a: de[a][1] if a in de and str(de[a][0]) == str(v) else "banco" for a, v in at.items()}
                pp = [[(q.x(), q.y()) for q in g.asMultiPoint()][0] if g.isMultipart() else (g.asPoint().x(), g.asPoint().y())] if d["geom"] == "p" else partes_linha(g) if d["geom"] == "l" else partes_area(g)
                for i, p in enumerate(pp):
                    if d["letra"] == "D":
                        k = self.rede.nova_aresta(self.rede.no_em(p[0], .3), self.rede.no_em(p[-1], .3), p[1:-1], at, fonte, **extra)
                    else:
                        k = f'{d["letra"]}{self.prox}'
                        self.prox += 1
                        self.fe[k] = dict(letra=d["letra"], g=d["geom"], geom=p if d["geom"] in "pa" else [p], at=dict(at), fonte=dict(fonte), **extra)
                    if i == 0:
                        ids[str(k)] = str(f["id"])
        eng = [(k, self._geo(k)) for k in self._massas()]
        for e, r in self.rede.arestas.items():
            p = self.rede.pts(e)
            c = QgsGeometry.fromPointXY(QgsPointXY(*ponto_em(p, comprimento(p) / 2)[0]))
            r["massa"] = next((k for k, g in eng if g.contains(c)), None)
        self.est.update(exclui_ids=exc, gravadas={}, ids=ids, justificados={})  # os códigos mudam: justificativa antiga iria para outra feição
        if self.est["destino"].get("elemnat_curva_nivel_l"):
            self.usar_curvas(self.est["destino"]["elemnat_curva_nivel_l"])
        self._guardar("carregar_do_destino", trechos=len(self.rede.arestas), outras=len(self.fe))
        return dict(trechos=len(self.rede.arestas), outras=dict(collections.Counter(f["letra"] for f in self.fe.values())), curvas=len(self.cn))

    @staticmethod
    def _toca(f, t, area):
        g = QgsGeometry(f.geometry())
        g.transform(t)
        return not g.isEmpty() and g.distance(area) < .5  # o que corre em cima da moldura também conta

    def flags(self):
        """Modo corretor: apontamentos do revisor ainda abertos, com a posição para ver() e as feições mais próximas."""
        out = []
        for s in "pla":
            for c in QgsProject.instance().mapLayersByName(f"aux_revisao_{s}"):
                t = self._tr(c.crs(), self.est["crs"])
                for f in c.getFeatures():
                    if limpo(f["corrigido"]) in (1, True):
                        continue
                    g = QgsGeometry(f.geometry())
                    g.transform(t)
                    p = g.pointOnSurface().asPoint() if s != "l" else g.interpolate(g.length() / 2).asPoint()
                    q = QgsGeometry.fromPointXY(p)
                    perto = sorted((round(self._geo(k).distance(q), 1), str(k), k) for k in list(self.rede.arestas) + list(self.fe))[:4]
                    out.append(dict(camada=c.name(), fid=f.id(), descricao=limpo(f["descricao"]), observacao=limpo(f["observacao"]), centro=(round(p.x(), 1), round(p.y(), 1)),
                                    proximas=[k for _, _, k in perto]))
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
        por, out = collections.defaultdict(list), []
        for k in list(self.rede.arestas) + list(self.fe):
            por["elemnat_trecho_drenagem_l" if isinstance(k, int) else self._nome_camada(self.fe[k]["letra"], self.fe[k]["g"])].append(self._item(k))
        for n, l in por.items():
            for a in self.modelo["camadas"][n]["atributos"]:
                k = a["nome"]
                v = [r for r in l if r["at"].get(k) not in (None, 9999)]
                if not v and not a["obrigatorio"] and k != "nome":
                    continue
                val = collections.Counter((a.get("valores") or {}).get(str(r["at"][k]), str(r["at"][k])) for r in v)
                fon = collections.Counter(r["fonte"].get(k, "valor inicial") for r in v)
                out.append(dict(camada=n, atributo=k, preenchidas=len(v), vazias=len(l) - len(v), valores=f"{len(val)} diferentes" if len(val) > 8 else ", ".join(f"{x} ({q})" for x, q in val.most_common()) or "-",
                                fontes=", ".join(f"{x}: {q}" for x, q in fon.most_common()) or "-"))
        return out

    def relatorio(self):
        """relatorio.md na pasta de trabalho."""
        v, s, c, co = self.validar(), self.situacao(), self.completude(), self.est.get("coerencia") or {}
        a = self._area().area() / 1e6
        im = QgsProject.instance().mapLayer(self.est["imagem"] or "")
        t = ["# Relatório da extração de hidrografia", ""] + ([f"**{self._aviso_teste()}**", ""] if self._aviso_teste() else []) + [
             f'Imagem: {im.name() if im else "não está aberta no projeto"}.', f'Modelo: {s["modelo"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}. Área: {dec(a)} km².',
             f'Trechos de drenagem: {s["trechos"]}, {dec(s["km"], 2)} km. Janelas conferidas: {s["janelas"] - s["janelas_por_ver"]} de {s["janelas"]}.', ""]
        t += ["## Outras feições", "", "| Código | Camada | Nome | Tipo | Medida |", "|---|---|---|---|---|"]
        for k, f in self.fe.items():
            d, g = self._def(k), self._geo(k)
            tp = next((x["valores"].get(str(f["at"].get("tipo")), "") for x in d["atributos"] if x["nome"] == "tipo"), "")
            t.append(f'| {k} | {self._nome_camada(f["letra"], f["g"])} | {f["at"].get("nome") or ""} | {tp} | ' + (f"{dec(g.area() / 1e4, 2)} ha" if f["g"] == "a" else f"{g.length():.0f} m" if f["g"] == "l" else "ponto") + " |")
        m = self.est["mdt"] or {}
        t += ["", "## Relevo e coerência", "", "MDT: " + ", ".join(f'{os.path.basename(x["arquivo"])} (unidade {x["unidade"]}, datum vertical {x["datum_vertical"] or "não informado"})' for x in m.get("arquivos", [])) + ".",
              f'Curvas de nível: {len(self.cn)}, origem: {self.est["fontes"].get("curvas", "nenhuma")}.']
        if co:
            t += [f'Drenagem no fundo do vale do MDT original: {dec(co["fundo_do_vale_pct"])}% dos pontos medidos.', f'Cruzamentos de curva com drenagem: {co["cruzamentos_curva"]}; níveis cruzados mais de uma vez no mesmo curso: {co["cruzamentos_repetidos"]}.',
                  f'Indício de mata (0 a 100): {co["mata_na_linha"]} na linha e {co["mata_a_80_m"]} a 80 m dela.']
        t += ["", "## Atributos preenchidos", "", "| Camada | Atributo | Preenchidas | Vazias | Valores | De onde veio |", "|---|---|---|---|---|---|"]
        t += [f'| {x["camada"]} | {x["atributo"]} | {x["preenchidas"]} | {x["vazias"]} | {x["valores"]} | {x["fontes"]} |' for x in self.tabela_atributos()]
        t += ["", "## Fontes que discordam", "", "Prioridade nos atributos: dado oficial (ANA, IBGE, DNIT), carta antiga do Exército, dado não oficial. A geometria é a da imagem.", ""]
        t += [f'- {x["id"]}, {x["atributo"]}: ficou "{x["ficou"]}" ({x["fonte"]}); preterido "{x["preterido"]}" ({x["fonte_preterida"]})' for x in self.divergencias()] or ["Nenhuma."]
        t += ["", "## Validação", "", f'Erros: {v["erros"]}. Valores incomuns a confirmar: {v["incomuns"]}. Pendências justificadas: {v["justificados"]}.', ""]
        t += [f'- {x["tipo"]}: {x["descricao"]} ({x["n"]})' for x in v["resumo"]] + [f"- {k} justificado: {x}" for k, x in self.est["justificados"].items()]
        t += ["", "## Rotinas finais do DSGTools", ""]
        r = self.est.get("dsgtools")
        if not r or "aviso" in r:
            t.append((r or {}).get("aviso", "Ainda não rodaram: gravar() as chama."))
        else:
            x, u = r["sobraram"], ["geometrias_invalidas", "vertices_intersecoes", "vertices_segmentos"]
            t += ["| Rotina | Acusou | Sobrou |", "|---|---|---|"] + [f"| {a} | {r[k]} | {x[k]} |" for a, k in zip(("Geometria inválida ou vértice repetido", "Vértice não compartilhado nas interseções", "Vértice não compartilhado em segmentos"), u)]
            t += [""] + [f'- Por corrigir: {q["motivo"]}, em {q["ponto"][0]}, {q["ponto"][1]}' for q in r["onde"]]
        t += ["", "## Completude", ""] + [f'- Retirado: {k} ({n}, {c["retiradas_m"][k]} m)' for k, n in c["retiradas"].items()]
        if c.get("fonte"):
            f = c["fonte"]
            t.append(f'- Rios da fonte na área: {f["metros"]} m; sem par no resultado: {f["sem_par_m"]} m.' + "".join(f'\n  - {x["m"]} m perto de {x["centro"]}' for x in f["faltam"][:20]))
        t.append(f'- Trechos desenhados só pela imagem: {len(c["so_na_imagem"])}.')
        t += ["", "## Observações das janelas", ""] + ([f"- {k}: {x}" for k, x in self.est["vistas"].items() if x != "conferida"] or ["Nenhuma."])
        t += ["", "## Passos", ""] + [f'- {x.get("hora", "")} {x["acao"]}: ' + ", ".join(f"{k}={str(z)[:120]}" for k, z in x.items() if k not in ("hora", "acao")) for x in self.est["registro"]]
        with open(self._arq("relatorio.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return dict(arquivo=self._arq("relatorio.md"), erros=v["erros"])

    def _mostra(self):
        """Espelho do trabalho, para o operador acompanhar na tela."""
        if not self.est["crs"]:
            return
        self._memoria("Hidrografia: drenagem em trabalho", "LineString", self.est["crs"], ["id", "nome", "tipo", "regime"],
                      [(self._geo(e), [e, r["at"].get("nome"), r["at"].get("tipo"), r["at"].get("regime")]) for e, r in self.rede.arestas.items()], "#00e5ff", 0.6)
        self._memoria("Hidrografia: água em trabalho", "Polygon", self.est["crs"], ["id", "nome", "tipo"],
                      [(self._geo(k), [k, f["at"].get("nome"), f["at"].get("tipo")]) for k, f in self.fe.items() if f["g"] == "a"], "#2f7bff", 0.4)
