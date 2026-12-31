# -*- coding: utf-8 -*-
"""Revisor de vegetação: confere delimitadores, centroides, polígonos, atributos e imagem, e só escreve flags em aux_revisao_p, _l e _a.

As camadas de vegetação, vias, ferrovia, hidrografia e área edificada são abertas apenas para leitura. Nada aqui chama startEditing() nelas.
"""
import collections
import hashlib
import json
import math
import os
import re
import uuid

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QMetaType, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen, QPolygonF

from .base import GEO, caixa_texto, leia, limpo
from .checagens import Checagens
from .comum import TSI, Comum, dec
from .faces import comprimento, linha, partes_area, partes_linha, poligono, ponto_em
from .duvidas import Duvidas

MARCA = "veg_rev"
DELIM, CENTRO, POLIG = "delimitador_vegetacao_l", "centroide_vegetacao_p", "cobter_vegetacao_a"


class Revisor(Duvidas, Checagens, Comum):
    """Uma revisão: uma área, uma imagem, um banco. O estado fica na pasta.

    Código da feição: L e fid para delimitador, C e fid para centroide, T e fid para terreno sujeito a inundação. Face é o pedaço do terreno fechado pelas linhas.
    """
    ESTADO = "revisao.json"

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = leia("parametros.json"), leia("modelo_vegetacao.json")
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, camadas={}, camadas_limite=None, fonte=None, revisao={}, modelo="2.0", moldura=True, bioma=None, limiares={}, subfase=None, impressao=None, ap=[], prox=1,
                        vistas={}, registro=[], feitas=[])
        self.f, self.sem_geometria, self._novos, self._fs = {}, [], [], None
        if os.path.exists(self._arq(self.ESTADO)):
            with open(self._arq(self.ESTADO), encoding="utf-8") as f:
                self.est.update(json.load(f))
            self.escala = escala or self.est.get("escala", self.escala)
            if self.est["camadas"] and all(QgsProject.instance().mapLayer(i) for i in self.est["camadas"].values()):
                self._carrega()

    # ============================================================== estado
    def _guardar(self, acao=None, **dados):
        if acao:
            self._registra(acao, dados)
        self._grava_estado()

    @property
    def modelo(self):
        return self.modelos[self.est["modelo"]]

    def _geo(self, k):
        return self.f[k]["g"]

    # ============================================================ preparo
    def definir(self, banco="delimitador_vegetacao_l", imagem=None, area=None, linhas=None, subfase_id=None, bioma=None, teste=False):
        """Diz o que revisar.

        banco: camada de delimitador (ou centroide) do banco; a outra e as de revisão, do mesmo banco, entram sozinhas.
        area: camada de moldura (usa a seleção, se houver), [xmin, ymin, xmax, ymax] em graus, ou "tela" (aí ponta na beirada não é erro).
        linhas: nomes das camadas que fecham os polígonos, se não forem as da EDGV Topo. Exemplo: {"R": ["minhas_vias"]}.
        imagem: a ortoimagem local ou o WMS abertos no QGIS; teste=True aceita mosaico da internet, só para experimentar.
        bioma: cerrado, mata_atlantica, caatinga, amazonia, pampa ou pantanal. Serve para estranhar tipo que não é dali.
        """
        if bioma is not None and bioma not in self.par["biomas"]["valor"]:
            return dict(erro="Bioma desconhecido.", biomas=list(self.par["biomas"]["valor"]))
        if imagem and (e := self._usa_imagem(imagem, teste or self.est.get("teste"))):
            return e
        ref = self._camada(banco)
        ogr = ref.providerType() == "ogr"
        fonte = (lambda c: c.source().split("|")[0]) if ogr else (lambda c: re.sub(r"\s*(table|key|estimatedmetadata|srid|type|checkPrimaryKeyUnicity|sql)=.*", "", c.source()))
        p = QgsProject.instance()

        def acha(n):
            l = [c for c in p.mapLayersByName(n) if fonte(c) == fonte(ref)]
            if not l and ogr:
                c = QgsVectorLayer(f"{fonte(ref)}|layername={n}", n, "ogr")
                if c.isValid():
                    p.addMapLayer(c)
                    l = [c]
            return l
        cams = {n: l[0].id() for n in (DELIM, CENTRO, POLIG, TSI) if (l := acha(n))}
        if DELIM not in cams or CENTRO not in cams:
            return dict(erro=f"Faltam {DELIM} ou {CENTRO} nesse banco.")
        nomes = self._camada(cams[CENTRO]).fields().names()
        if "tipo" not in nomes:
            return dict(erro="O centroide não segue a EDGV Topo: falta o atributo tipo.")
        if self.est["fonte"] not in (None, fonte(ref)):  # outro banco: outra revisão
            self.est.update(ap=[], prox=1, vistas={}, feitas=[])
        self.est.update(camadas=cams, fonte=fonte(ref), modelo="2.0" if "geocodigo" in nomes else "1.4", revisao={})
        if bioma is not None:
            self.est["bioma"] = bioma
        if subfase_id is not None:
            self.est["subfase"] = int(subfase_id)
        if linhas is not None:
            velhas, self.est["camadas_limite"] = self.est["camadas_limite"], linhas
            if (cur := self._curvas_no_limite()):
                self.est["camadas_limite"] = velhas
                return dict(erro=f"Curva de nível não fecha polígono: {', '.join(cur)}. É relevo, não é linha no terreno. Tire-a de linhas; onde só ela passa, falta o delimitador.")
        if area is not None:
            if not self._le_area(area):
                return dict(erro="Área vazia.")
            self.est["moldura"] = not (isinstance(area, str) and area == "tela")
        if not self.est["area"]:
            return dict(erro="Informe a area.")
        for s in "pla":
            l = acha(f"aux_revisao_{s}") or p.mapLayersByName(f"aux_revisao_{s}")
            if l:
                self.est["revisao"][s] = l[0].id()
        self._lim = self._cur = None
        self._carrega()
        self.est["impressao"] = self._impressao()
        self._guardar("definir", banco=os.path.basename(str(fonte(ref))) if ogr else ref.name(), modelo=self.est["modelo"], feicoes=len(self.f))
        return self.situacao()

    def criar_camadas_revisao(self, caminho):
        """Só para banco sem as camadas de revisão: cria aux_revisao_p, _l e _a num GeoPackage novo, à parte."""
        if os.path.exists(caminho):
            return dict(erro="O arquivo já existe.")
        T, campos = QMetaType.Type, QgsFields()
        for n, t in (("id", T.QString), ("geocodigo", T.QString), ("descricao", T.QString), ("subfase_id", T.Int), ("corrigido", T.Int), ("justificativa", T.QString), ("observacao", T.QString)):
            f = QgsField(n, t)
            if t == T.QString:
                f.setLength(255)
            campos.append(f)
        for i, (s, g) in enumerate((("p", QgsWkbTypes.Type.MultiPoint), ("l", QgsWkbTypes.Type.MultiLineString), ("a", QgsWkbTypes.Type.MultiPolygon))):
            o = QgsVectorFileWriter.SaveVectorOptions()
            o.driverName, o.layerName, o.layerOptions = "GPKG", f"aux_revisao_{s}", ["GEOMETRY_NAME=geom", "FID=fid"]
            if i:
                o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
            w = QgsVectorFileWriter.create(caminho, campos, g, QgsCoordinateReferenceSystem(GEO), QgsProject.instance().transformContext(), o)
            if w.hasError() != QgsVectorFileWriter.WriterError.NoError:
                raise RuntimeError(w.errorMessage())
            del w
            c = QgsVectorLayer(f"{caminho}|layername=aux_revisao_{s}", f"aux_revisao_{s}", "ogr")
            QgsProject.instance().addMapLayer(c)
            self.est["revisao"][s] = c.id()
        self._guardar("criar_camadas_revisao", caminho=caminho)
        return dict(caminho=caminho)

    def _carrega(self):
        """Lê as feições da área."""
        perto = self._area().buffer(50, 4)
        self.f, self.sem_geometria, self._fs = {}, [], None
        for n, letra in ((DELIM, "L"), (CENTRO, "C"), (TSI, "T")):
            if n not in self.est["camadas"]:
                continue
            c = self._camada(self.est["camadas"][n])
            t, campos = self._tr(c.crs(), self.est["crs"]), c.fields().names()
            for f in c.getFeatures():
                k = f"{letra}{f.id()}"
                if not f.hasGeometry() or f.geometry().isEmpty():
                    self.sem_geometria.append(k)
                    continue
                g = QgsGeometry(f.geometry())
                g.transform(t)
                if not g.intersects(perto):
                    continue
                at = {a["nome"]: limpo(f[a["nome"]]) for a in self.modelo["camadas"][n]["atributos"] if a["nome"] in campos}
                x = dict(cam=n, letra=letra, fid=f.id(), id=limpo(f["id"]) if "id" in campos else None, g=g, at=at)
                if letra == "L":
                    p = partes_linha(g)
                    x.update(pts=max(p, key=comprimento), partes=len(p))
                elif letra == "T":
                    x.update(partes=len(partes_area(g)), obs=str(limpo(f["observacao"]) or "") if "observacao" in campos else "")
                else:
                    q = [(z.x(), z.y()) for z in (g.asMultiPoint() if g.isMultipart() else [g.asPoint()])]
                    x.update(p=q[0], partes=len(q))
                self.f[k] = x

    def _impressao(self):
        """Impressão digital das camadas inteiras (geometria e atributos), para provar que nada mudou."""
        h = hashlib.sha256()
        for n, i in sorted(self.est["camadas"].items()):
            h.update(n.encode())
            for f in sorted(self._camada(i).getFeatures(), key=lambda f: f.id()):
                h.update(repr((f.id(), [None if limpo(x) is None else str(x) for x in f.attributes()])).encode("utf-8"))
                h.update(bytes(f.geometry().asWkb()))
        return h.hexdigest()

    def situacao(self):
        """Onde a revisão está e o que falta."""
        j, ap = self.janelas(), self.est["ap"]
        lim = self._limites()
        s = dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, delimitadores=sum(x["letra"] == "L" for x in self.f.values()),
                 km_delimitador=round(sum(comprimento(x["pts"]) for x in self.f.values() if x["letra"] == "L") / 1000, 2), centroides=sum(x["letra"] == "C" for x in self.f.values()), terrenos_sujeitos_a_inundacao=sum(x["letra"] == "T" for x in self.f.values()),
                 faces=len(self._faces()), camadas_revisao=sorted(self.est["revisao"]), flags=sum(x["sit"] == "flag" for x in ap), a_triar=len(self._abertos()),
                 descartados=sum(x["sit"] == "descartado" for x in ap), janelas=j["total"], janelas_por_ver=j["por_ver"], checagens_feitas=self.est["feitas"])
        falta = [n for x in "RFHA" for n in self.par["linhas"][x][:1] if not self._camadas_de(x)]
        if falta or not lim:
            s["aviso_linhas"] = f"Camadas que fecham os polígonos não abertas: {', '.join(falta)}. Se existem no banco e têm feições nesta área, abra-as: sem elas aparecem erros falsos."
        if (osm := self._limites_de_osm()):
            s["aviso_fonte"] = f"Limites de fonte não oficial: {', '.join(osm)}. A geometria do OSM e parecidos não pode ser copiada; avise o operador."
        if self.est.get("teste"):
            s["aviso_teste"] = "Imagem da internet: só teste, não serve para produção."
        if not self.est["bioma"]:
            s["aviso_bioma"] = "Bioma não informado: a checagem de tipo que não é da região fica de fora."
        if self.est["camadas"] and TSI not in self.est["camadas"]:
            s["aviso_tsi"] = f"O banco não tem a camada {TSI}: todo brejo ou pântano vai sair como falta de terreno sujeito a inundação."
        if len(self.est["revisao"]) < 3:
            s["aviso"] = "Faltam camadas aux_revisao no projeto e no banco; veja criar_camadas_revisao(caminho)."
        if self.est["camadas"] and not self.f:
            s["sem_feicoes"] = "As camadas do banco não estão abertas neste projeto (ou a área está vazia): chame definir() de novo; as decisões tomadas continuam."
        return s

    def limiares(self, **novos):
        """Muda os limiares de brilho, cor e textura desta revisão, quando a imagem é de outra data ou sensor. Sem nada, mostra os atuais."""
        ruim = set(novos) - set(self.par["limiares"]["valor"])
        if ruim:
            return dict(erro=f"Limiar desconhecido: {', '.join(sorted(ruim))}.", atuais=self._limiares())
        if novos:
            self.est["limiares"] = dict(self.est["limiares"], **novos)
            self._guardar("limiares", **novos)
        return self._limiares()

    # ======================================================= apontamentos
    @staticmethod
    def _centro(x):
        if x["tipo"] == "p":
            return tuple(x["geom"])
        if x["tipo"] == "l":
            return ponto_em(x["geom"], comprimento(x["geom"]) / 2)[0]
        p = x["geom"][:-1]
        return (sum(q[0] for q in p) / len(p), sum(q[1] for q in p) / len(p))

    def _entra(self, familia):
        """Troca os apontamentos da família de códigos, mantendo o que já foi decidido na triagem."""
        def ch(x):
            c = self._centro(x)
            return (x["cod"], tuple(sorted(x["fs"])), x.get("campo"), round(c[0] / 5), round(c[1] / 5))
        area = self._area()
        novos = [x for x in self._novos if not (x["tipo"] == "p" and not self._dentro(x["geom"]) and self._borda(x["geom"]) > 1)
                 and not (x["tipo"] == "l" and not linha(x["geom"]).intersects(area))]
        velhos = {ch(x): x for x in self.est["ap"] if x["cod"] in familia and x["origem"] == "regra"}
        self.est["ap"] = [x for x in self.est["ap"] if x["cod"] not in familia or x["origem"] != "regra"]
        for x in novos:
            v = velhos.get(ch(x))
            x = dict(x, geom=[list(q) for q in x["geom"]] if x["tipo"] != "p" else list(x["geom"]), origem="regra")
            if v:
                x.update(n=v["n"], sit=v["sit"], motivo=v.get("motivo"))
            else:
                x.update(n=self.est["prox"], sit="flag" if x["grav"] == "erro" else "triar")
                self.est["prox"] += 1
            self.est["ap"].append(x)
        c = collections.Counter((x["cod"], x["grav"]) for x in novos)
        self._novos = []
        return dict(erros=sum(x["grav"] == "erro" for x in novos), a_confirmar=sum(x["grav"] != "erro" for x in novos), por_codigo={f"{k} {g}": n for (k, g), n in sorted(c.items())})

    def _codigos(self, *letras):
        return {f"{l}{i:02d}" for l in letras for i in range(1, 20)}

    def _feito(self, n):
        if n not in self.est["feitas"]:
            self.est["feitas"].append(n)

    def verificar(self):
        """Tudo o que não depende de imagem: geometria, delimitadores, centroides, mínimos, atributos, polígonos e terreno sujeito a inundação."""
        self._carrega()
        self._novos = []
        self._ch_geometria()
        self._ch_delimitadores()
        self._ch_centroides()
        self._ch_atributos()
        self._ch_poligonos()
        self._ch_tsi()
        self._ch_duvidas()
        r = self._entra(self._codigos("G", "D", "C", "M", "A", "P", "T") | {"Q01"})
        self._feito("regras")
        self._guardar("verificar", **{k: r[k] for k in ("erros", "a_confirmar")})
        return dict(feicoes=len(self.f), faces=sum(not x["agua"] for x in self._faces()), poligonos=len(self._pol), **r)

    def medir(self):
        """Compara com a imagem: mancha de outro aspecto dentro de um tipo, delimitador fora do lugar, polígono diferente dos outros do mesmo tipo. Tudo vai para a triagem."""
        self._novos = []
        self._ch_imagem()
        r = self._entra(self._codigos("I"))
        self._feito("imagem")
        self._guardar("medir", **{k: r[k] for k in ("erros", "a_confirmar")})
        return r

    # ============================================================ triagem
    @staticmethod
    def _chave(x):
        """Apontamentos sobre o mesmo atributo da mesma feição são uma pergunta só."""
        return f'{x["fs"][0]}/{x["campo"]}' if x.get("campo") and x["fs"] else x["n"]

    def _abertos(self):
        ja, out = {self._chave(x) for x in self.est["ap"] if x["sit"] == "flag"}, collections.OrderedDict()
        for x in self.est["ap"]:
            if x["sit"] == "triar" and self._chave(x) not in ja:
                out.setdefault(self._chave(x), []).append(x)
        return list(out.values())

    def _alvo(self, P, x, c, lado, px, ox, oy):
        def T(p):
            return QPointF(ox + (p[0] - c[0] + lado / 2) * px / lado, oy + (c[1] + lado / 2 - p[1]) * px / lado)
        P.setPen(QPen(QColor("#ffff00"), 2.5))
        if x["tipo"] == "p":
            P.drawEllipse(T(x["geom"]), 13, 13)
        else:
            P.save()
            P.setClipRect(QRectF(ox, oy, px, px))
            P.drawPolyline(QPolygonF([T(q) for q in x["geom"]]))
            P.restore()

    def _pinta(self, P, centro, lado, px, ox=0, oy=0, ids=False, forte=80):
        """Cada face com a cor do seu tipo; branca, a que está sem centroide; com dois tipos, hachura vermelha."""
        fs = self._faces()
        self._pinta_faces(P, [(i, x["g"], "mascara" if x["agua"] else x["v"]) for i, x in enumerate(fs)], centro, lado, px, ox, oy, ids, forte)
        P.save()
        P.setClipRect(QRectF(ox, oy, px, px))
        for x in fs:
            if len(x["c"]) > 1 and not x["agua"]:
                P.fillPath(self._caminho(x["g"], lambda q: QPointF(ox + (q[0] - centro[0] + lado / 2) * px / lado, oy + (centro[1] + lado / 2 - q[1]) * px / lado)), QBrush(QColor(255, 0, 0, 200), Qt.BrushStyle.BDiagPattern))
        P.restore()
        self._pinta_tsi(P, [x["g"] for x in self.f.values() if x["letra"] == "T"], centro, lado, px, ox, oy)

    def _lista(self):
        return [("", letra, "l", [p]) for letra, p in self._limites()] + [(k, "L", "l", [x["pts"]]) for k, x in self.f.items() if x["letra"] == "L"] + \
               [(k, "C", "p", x["p"]) for k, x in self.f.items() if x["letra"] == "C"] + \
               [(k, "T", "a", a) for k, x in self.f.items() if x["letra"] == "T" for a in partes_area(x["g"])]

    def triagem(self, pagina=1, ns=None, colunas=2, linhas=3, px=440):
        """Painel com os apontamentos a confirmar: à esquerda a imagem limpa, à direita com as linhas e o alvo em amarelo. Olhe e chame confirmar() ou descartar()."""
        l = [[x] for x in self.est["ap"] if x["n"] in ns] if ns else self._abertos()
        k = colunas * linhas
        lote = l[(pagina - 1) * k: pagina * k]
        if not lote:
            return dict(a_triar=0)
        tot = QImage(px * colunas * 2, px * math.ceil(len(lote) / colunas), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        im = self._camada(self.est["imagem"])
        for i, g in enumerate(lote):
            x, ox, oy = g[0], (i % colunas) * px * 2, (i // colunas) * px
            c, lado = self._centro(x), 400.0
            if x["tipo"] != "p":
                xs, ys = [q[0] for q in x["geom"]], [q[1] for q in x["geom"]]
                c, lado = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), min(3000.0, max(300.0, 1.3 * max(max(xs) - min(xs), max(ys) - min(ys))))
            q = self._render(c[0], c[1], lado, px, [im])
            P.drawImage(ox, oy, q)
            P.drawImage(ox + px, oy, q)
            self._pinta(P, c, lado, px, ox + px, oy, forte=45)
            self._desenha(P, self._lista(), c, lado, px, ox + px, oy, grosso=1.5)
            self._alvo(P, x, c, lado, px, ox + px, oy)
            P.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            caixa_texto(P, ox, oy, px * 2, 18, f"n {x['n']}  {x['cod']}  {lado:.0f} m", "#ffe600", 255)
            P.setPen(QPen(QColor("black"), 3))
            P.drawRect(QRectF(ox, oy, px * 2, px))
        P.end()
        arq = self._arq(f"triagem_{pagina}.jpg")
        tot.save(arq, "JPG", 88)
        return dict(arquivo=arq, paginas=math.ceil(len(l) / k), a_triar=len(l), itens=[dict(n=g[0]["n"], cod=g[0]["cod"], feicoes=g[0]["fs"], desc="; ".join(dict.fromkeys(y["desc"] for y in g))) for g in lote])

    def _decide(self, ns, sit, motivo):
        ns = {ns} if isinstance(ns, int) else set(ns)
        ch = {self._chave(x) for x in self.est["ap"] if x["n"] in ns}
        ach = [x for x in self.est["ap"] if x["n"] in ns or x["sit"] == "triar" and self._chave(x) in ch]
        for x in ach:
            x.update(sit=sit, motivo=motivo)
        self._guardar("confirmar" if sit == "flag" else "descartar", numeros=sorted(x["n"] for x in ach), motivo=motivo)
        return dict(alterados=len(ach), nao_achados=sorted(ns - {x["n"] for x in ach}), a_triar=len(self._abertos()))

    def confirmar(self, ns, descricao=None):
        """É erro: vira flag. descricao troca o texto, se você souber dizer melhor o que o corretor deve fazer."""
        r = self._decide(ns, "flag", "conferido na imagem")
        if descricao:
            for x in self.est["ap"]:
                if x["n"] in ({ns} if isinstance(ns, int) else set(ns)):
                    x["desc"] = descricao
            self._guardar()
        return r

    def descartar(self, ns, motivo):
        """Não é erro. O motivo vai para o relatório. Serve também para uma flag de regra que a imagem desmente."""
        if not str(motivo or "").strip():
            return dict(erro="Diga o motivo.")
        return self._decide(ns, "descartado", motivo)

    def apontar(self, descricao, ponto=None, linha=None, area=None, vista=None, feicoes=(), campo=None):
        """Flag do que você viu na imagem e nenhuma regra pegou. Use um de: ponto, linha ou area.

        Com vista, as coordenadas são pixels do arquivo de ver(); sem vista, são UTM.
        """
        dado = [(t, g) for t, g in (("p", ponto), ("l", linha), ("a", area)) if g is not None]
        if len(dado) != 1:
            return dict(erro="Informe só um: ponto, linha ou area.")
        t, g = dado[0]
        g = [self._coord(g, vista)] if t == "p" else [self._coord(q, vista) for q in g]
        if t == "l" and len(g) < 2 or t == "a" and len(g) < 3:
            return dict(erro="Pontos de menos.")
        if t == "a" and g[0] != g[-1]:
            g.append(g[0])
        if not any(self._dentro(q) or self._borda(q) < 1 for q in g):
            return dict(erro="Fora da área de revisão.")
        onde = QgsGeometry.fromPointXY(QgsPointXY(*g[0])) if t == "p" else QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in g]) if t == "l" else poligono([g])
        longe = {k: round(self._geo(k).distance(onde)) for k in feicoes if k in self.f and self._geo(k).distance(onde) > 150}
        if longe:
            return dict(erro="A feição citada está longe do lugar apontado; confira a vista usada.", distancia_m=longe)
        n = self.est["prox"]
        self.est["prox"] += 1
        self.est["ap"].append(dict(n=n, cod="V01", grav="erro", tipo=t, geom=list(g[0]) if t == "p" else [list(q) for q in g], fs=list(feicoes), campo=campo, desc=descricao, sit="flag",
                                   origem="olho", motivo="visto na imagem"))
        self._guardar("apontar", n=n, descricao=descricao)
        return dict(n=n)

    # ============================================================== visão
    def ver(self, janela=None, centro=None, lado=None, vetor=True, ids=True, px=1200):
        """Desenha a vista e devolve o arquivo para OLHAR. Réguas de 100 em 100 pixels.

        janela: código de janelas(), ou centro=(x, y) em UTM e lado em metros; sem nada, a área inteira.
        Cada tipo de vegetação com a sua cor e, no rótulo, número da face e código do tipo; branco: sem centroide; hachura vermelha: mais de um centroide. Linhas: amarelo via, branco ferrovia, azul água, laranja área edificada, rosa delimitador. Hachura azul e T: terreno sujeito a inundação. Círculo branco: flag já feita.
        """
        if janela:
            j = self.janelas()
            if janela not in j["centros"]:
                return dict(erro=f"Janela {janela} não existe.")
            centro, lado = j["centros"][janela], j["lado_m"] * 1.06
        elif not centro:
            b = self._area().boundingBox()
            centro, lado = (b.center().x(), b.center().y()), lado or max(b.width(), b.height()) * 1.04
        lado = lado or 800.0
        q = self._render(centro[0], centro[1], lado, px, [self._camada(self.est["imagem"])])
        nome = f"vista_{janela or f'{centro[0]:.0f}_{centro[1]:.0f}_{lado:.0f}'}"
        if vetor:
            P = QPainter(q)
            P.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._pinta(P, centro, lado, px, ids=ids, forte=60)
            P.setPen(QPen(QColor("white"), 1.5))
            for x in self.est["ap"]:
                c = self._centro(x)
                if x["sit"] == "flag" and abs(c[0] - centro[0]) < lado / 2 and abs(c[1] - centro[1]) < lado / 2:
                    P.drawEllipse(QPointF((c[0] - centro[0] + lado / 2) * px / lado, (centro[1] + lado / 2 - c[1]) * px / lado), 16, 16)
            P.end()
        arq, vis = self._tela(q, self._lista() if vetor else [], centro, lado, px, nome, ids)
        return dict(arquivo=arq, vista=nome, metros_por_pixel=round(lado / px, 3), delimitadores=[k for k in vis if str(k).startswith("L")])

    # ============================================================ gravação
    def _montar(self):
        """Apontamentos aceitos -> flags. Os de atributo da mesma feição viram um ponto só."""
        out, por = [], collections.OrderedDict()
        ja = {self._chave(x) for x in self.est["ap"] if x["sit"] == "flag"}
        for x in self.est["ap"]:
            if x["sit"] == "descartado" or x["sit"] == "triar" and self._chave(x) in ja:
                continue
            duvida = x["sit"] == "triar"
            if x.get("campo") and x["fs"] and x["tipo"] == "p":
                por.setdefault((x["fs"][0], duvida), []).append(x)
            else:
                out.append((x["tipo"], x["geom"], [x], duvida))
        for (_, duvida), l in por.items():
            l.sort(key=lambda x: x["cod"])
            campos, ficam = set(), []
            for x in l:  # um texto por atributo: a regra vem antes da comparação
                if x["campo"] not in campos or x["origem"] == "olho":
                    campos.add(x["campo"])
                    ficam.append(x)
            lote, tam = [], 0
            for x in ficam:
                if lote and tam + len(x["desc"]) > 190:
                    out.append(("p", lote[0]["geom"], lote, duvida))
                    lote, tam = [], 0
                lote.append(x)
                tam += len(x["desc"]) + 3
            out.append(("p", lote[0]["geom"], lote, duvida))
        return out

    def _nome_pasta(self):
        return os.path.basename(self.pasta).replace(" ", "_")[:40]

    def gravar_flags(self, mesmo_com_pendencias=False, salvar=False):
        """Escreve as flags em aux_revisao_p, _l e _a, em edição, para o operador conferir e salvar.

        Regravar troca só as flags deste agente que o corretor ainda não tocou. Não mexe em flag de outra pessoa.
        """
        if self.est["imagem"] and (e := self._confere_imagem(self._camada(self.est["imagem"]), self.est.get("teste"))):
            return e
        s = self.situacao()
        pend = {k: s[k] for k in ("a_triar", "janelas_por_ver") if s[k]}
        falta = [x for x in ("regras", "imagem") if x not in self.est["feitas"]]
        if falta:
            pend["checagens_por_fazer"] = falta
        if pend and not mesmo_com_pendencias:
            return dict(erro="A revisão não terminou; conclua ou chame com mesmo_com_pendencias=True e explique ao operador.", pendencias=pend)
        if len(self.est["revisao"]) < 3:
            return dict(erro="Faltam camadas aux_revisao_p, _l ou _a.")
        antes = self._impressao()
        feitas, novas, tirou, tratadas = collections.Counter(), collections.defaultdict(list), 0, set()
        cams = {t: self._camada(i) for t, i in self.est["revisao"].items()}
        for t, c in cams.items():
            if not c.isEditable() and not c.startEditing():
                return dict(erro=f"A camada {c.name()} não aceita edição.")
        for t, c in cams.items():
            sai = []
            for f in c.getFeatures():
                m = re.match(rf"{MARCA} \[(.*?)\]", str(limpo(f["observacao"]) or ""))
                if m and m.group(1) == self._nome_pasta():
                    if limpo(f["corrigido"]) in (1, True) or limpo(f["justificativa"]):
                        tratadas.add((t, str(f["descricao"])))
                    else:
                        sai.append(f.id())
            c.beginEditCommand("Agente revisor de vegetação")
            c.deleteFeatures(sai)
            tirou += len(sai)
        for t, geom, l, duvida in self._montar():
            c, fs = cams[t], list(dict.fromkeys(v for x in l for v in x["fs"]))
            desc = ("Confirmar: " if duvida else "") + "; ".join(x["desc"] for x in l)
            desc = desc if len(desc) <= 255 else desc[:252] + "..."
            if (t, desc) in tratadas:
                continue
            g = QgsGeometry.fromPointXY(QgsPointXY(*geom)) if t == "p" else linha(geom) if t == "l" else poligono([geom])
            g.transform(self._tr(self.est["crs"], c.crs()))
            if QgsWkbTypes.isMultiType(c.wkbType()):
                g.convertToMultiType()
            f = QgsFeature(c.fields())
            f.setGeometry(g)
            u = str(uuid.uuid4())
            onde = ", ".join(f'{self.f[v]["cam"]} {self.f[v]["fid"]}' if v in self.f else v for v in fs[:4])
            vals = dict(id=u, geocodigo=u, descricao=desc, subfase_id=self.est["subfase"], corrigido=2,
                        observacao=(f"{MARCA} [{self._nome_pasta()}] {'+'.join(sorted({x['cod'] for x in l}))}" + (f" em {onde}" if fs else ""))[:255])
            for k, v in vals.items():
                i = c.fields().indexOf(k)
                if i >= 0 and v is not None:
                    f.setAttribute(i, False if k == "corrigido" and c.fields()[i].type() == QMetaType.Type.Bool else v)
            novas[t].append(f)
            feitas[c.name()] += 1
        for t, c in cams.items():
            ok = c.addFeatures(novas[t]) if novas[t] else True
            c.endEditCommand()
            if not ok:
                return dict(erro=f"O QGIS recusou as flags em {c.name()}.")
            if salvar and not c.commitChanges():
                return dict(erro=f"Falha ao salvar {c.name()}.", detalhe=c.commitErrors())
            c.triggerRepaint()
        intacta = self._impressao() == antes
        self._guardar("gravar_flags", flags=dict(feitas), salvo=salvar, pendencias=pend, camadas_intactas=intacta)
        return dict(flags=dict(feitas), total=sum(feitas.values()), substituidas=tirou, salvo=salvar, pendencias=pend, vegetacao_intacta=intacta,
                    mudou_desde_o_inicio=antes != self.est["impressao"], relatorio=self.relatorio())

    def relatorio(self):
        """relatorio_revisao.md na pasta de trabalho."""
        s, ap = self.situacao(), self.est["ap"]
        t = ["# Relatório da revisão de vegetação", ""] + (["**TESTE: imagem da internet. Esta revisão não serve para produção.**", ""] if self.est.get("teste") else []) + ([f"Atenção: {s['aviso_fonte']}", ""] if s.get("aviso_fonte") else []) + [ f'Modelo: {s["modelo"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}. Área: {dec(self._area().area() / 1e6)} km².',
             f'Delimitadores: {s["delimitadores"]}, {dec(s["km_delimitador"], 2)} km. Centroides: {s["centroides"]}. Terrenos sujeitos a inundação: {s["terrenos_sujeitos_a_inundacao"]}. Polígonos fechados pelas linhas: {s["faces"]}. Janelas olhadas: {s["janelas"] - s["janelas_por_ver"]} de {s["janelas"]}.',
             f'Checagens feitas: {", ".join(s["checagens_feitas"]) or "nenhuma"}.',
             "As camadas de vegetação não foram alteradas pelo revisor.", "", "## Flags", "", "| Nº | Camada | Código | Feição | O que está errado | Como foi achado |", "|---|---|---|---|---|---|"]

        def como(x):
            return "visto na imagem" if x["origem"] == "olho" else "regra" if x["grav"] == "erro" else "indicado por regra, conferido na imagem" if x["sit"] == "flag" else "regra, sem conferência"
        for x in ap:
            if x["sit"] != "descartado":
                d = x["desc"].replace("|", "/")
                t.append(f'| {x["n"]} | aux_revisao_{x["tipo"]} | {x["cod"]} | {", ".join(x["fs"][:8])} | {"Confirmar: " if x["sit"] == "triar" else ""}{d} | {como(x)} |')
        fora = [x for x in ap if x["sit"] == "descartado"]
        t += ["", "Código da feição: L delimitador, C centroide, T terreno sujeito a inundação; depois o fid.",
              "Erros de atributo da mesma feição ficam juntos num ponto só na camada.", "", "## Indicações descartadas", ""]
        t += [f'- {x["cod"]}, {", ".join(x["fs"][:4]) or "-"}: {x["desc"]}. Motivo: {x["motivo"]}' for x in fora] or ["Nenhuma."]
        t += ["", "## Observações das janelas", ""] + ([f"- {k}: {v}" for k, v in self.est["vistas"].items() if v != "conferida"] or ["Nenhuma."])
        with open(self._arq("relatorio_revisao.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return self._arq("relatorio_revisao.md")
