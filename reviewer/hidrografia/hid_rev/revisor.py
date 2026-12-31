# -*- coding: utf-8 -*-
"""Revisor de hidrografia: confere geometria, rede, atributos, relevo e imagem, e só escreve flags em aux_revisao_p, _l e _a.

As camadas de hidrografia são abertas apenas para leitura. Nada aqui chama startEditing() nelas.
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
from qgis.PyQt.QtCore import QMetaType, QPointF, QRectF
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF

from .base import GEO, SO_CONSULTA, Tarefa, busca, caixa_texto, e_osm, imagem_de, leia, limpo
from .checagens import Checagens
from .insumos import ANA, ANA_MASSAS, Insumos, dec, linha, partes_area, poligono
from .rede import comprimento, ponto_em
from .duvidas import Duvidas

MARCA = "hid_rev"
AUX = ("centroide_massa_dagua_p", "centroide_ilha_p", "delimitador_massa_dagua_l")


class Revisor(Duvidas, Checagens, Insumos, Tarefa):
    """Uma revisão: uma área, uma imagem, um banco. O estado fica na pasta."""
    ESTADO = "revisao.json"

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = leia("parametros.json"), leia("modelo_hidro.json")
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, camadas={}, fonte=None, revisao={}, modelo="2.0", moldura=True, subfase=None, impressao=None, mdt=None,
                        equidistancia=self.par["equidistancia_m"]["valor"] * max(1, self.escala // 25000), ap=[], prox=1, vistas={}, atributos_vistos=[], registro=[], fontes={}, feitas=[])
        self.f, self.auxiliares, self.sem_geometria, self._g, self._novos, self._gs = {}, {n: [] for n in AUX}, [], None, [], {}
        self.nos, self.no_de, self.chega, self.segue = [], {}, {}, {}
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
        if k not in self._gs:
            f = self.f[k]
            self._gs[k] = QgsGeometry.fromPointXY(QgsPointXY(*f["geom"])) if f["g"] == "p" else linha(f["geom"][0]) if f["g"] == "l" else poligono(f["geom"])
        return self._gs[k]

    def _meio(self, k):
        f = self.f[k]
        if f["g"] == "p":
            return tuple(f["geom"])
        if f["g"] == "l":
            L = comprimento(f["geom"][0])
            c = [ponto_em(f["geom"][0], L * s)[0] for s in (.5, .4, .6, .25, .75, .1, .9)]
            return next((q for q in c if self._dentro(q)), c[0])
        q = self._geo(k).makeValid().intersection(self._area()).pointOnSurface()
        q = (q if not q.isEmpty() else self._geo(k).pointOnSurface()).asPoint()
        return (q.x(), q.y())

    def _centro_area(self):
        q = self._area().centroid().asPoint()
        return (q.x(), q.y())

    def _v(self, k, campo):
        """Valor do atributo como o operador lê: nome do domínio e código."""
        v = self.f[k]["at"].get(campo)
        d = next((a.get("valores") or {} for a in self.modelo["camadas"][self.f[k]["cam"]]["atributos"] if a["nome"] == campo), {})
        return "vazio" if v is None else f"{d[str(v)]} ({v})" if str(v) in d else str(v)

    # ============================================================ preparo
    def definir(self, banco="elemnat_trecho_drenagem_l", imagem=None, area=None, equidistancia=None, subfase_id=None, teste=False):
        """Diz o que revisar.

        banco: nome ou id de uma camada de hidrografia do banco; as outras do mesmo banco abertas no projeto entram sozinhas.
        imagem: arquivo local ou WMS aberto no projeto. O Google Satellite é recusado, salvo com teste=True, a pedido do operador.
        area: camada de moldura (usa a seleção, se houver), [xmin, ymin, xmax, ymax] em graus, ou "tela" (aí ponta na beirada não é erro).
        """
        if imagem:
            erro = self._usa_imagem(imagem, teste)
            if erro:
                return erro
        ref = self._camada(banco)
        ogr = ref.providerType() == "ogr"
        fonte = (lambda c: c.source().split("|")[0]) if ogr else (lambda c: re.sub(r"\s*(table|key|estimatedmetadata|srid|type|checkPrimaryKeyUnicity|sql)=.*", "", c.source()))
        p, cams = QgsProject.instance(), {}
        for n in self.modelos["2.0"]["camadas"]:
            l = [c for c in p.mapLayersByName(n) if fonte(c) == fonte(ref)]
            if not l and ogr:
                c = QgsVectorLayer(f"{fonte(ref)}|layername={n}", n, "ogr")
                if c.isValid():
                    p.addMapLayer(c)
                    l = [c]
            if l:
                cams[n] = l[0].id()
        if "elemnat_trecho_drenagem_l" not in cams:
            return dict(erro="Falta a camada elemnat_trecho_drenagem_l nesse banco.")
        nomes = self._camada(cams["elemnat_trecho_drenagem_l"]).fields().names()
        modelo = "2.0" if "limite_legal" in nomes else "1.4"
        falta = [a["nome"] for a in self.modelos[modelo]["camadas"]["elemnat_trecho_drenagem_l"]["atributos"] if a["nome"] not in nomes]
        if falta:
            return dict(erro="A camada de drenagem não segue a EDGV Topo 1.4 nem 2.0.", campos_ausentes=falta)
        if self.est["fonte"] not in (None, fonte(ref)):  # outro banco: outra revisão
            self.est.update(ap=[], prox=1, vistas={}, atributos_vistos=[], feitas=[], nomes_fontes={}, ap_fontes={})
        self.est.update(camadas=cams, fonte=fonte(ref), modelo=modelo, revisao={})
        if equidistancia:
            self.est["equidistancia"] = equidistancia
        if subfase_id is not None:
            self.est["subfase"] = int(subfase_id)
        if area is not None:
            if not self._le_area(area):
                return dict(erro="Área vazia.")
            self.est["moldura"] = not (isinstance(area, str) and area == "tela")
        if not self.est["area"]:
            return dict(erro="Informe a area.")
        for s in "pla":  # as camadas de revisão do mesmo banco
            n = f"aux_revisao_{s}"
            l = [c for c in p.mapLayersByName(n) if fonte(c) == fonte(ref)]
            if not l and ogr:
                c = QgsVectorLayer(f"{fonte(ref)}|layername={n}", n, "ogr")
                if c.isValid():
                    p.addMapLayer(c)
                    l = [c]
            l = l or p.mapLayersByName(n)
            if l:
                self.est["revisao"][s] = l[0].id()
        self._carrega()
        self.est["impressao"] = self._impressao()
        self._guardar("definir", banco=os.path.basename(str(fonte(ref))) if ogr else ref.name(), modelo=modelo, feicoes=len(self.f))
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
        """Lê as feições da área. Código da feição: letra da classe, letra da geometria (menos em drenagem) e fid."""
        area = self._area()
        perto = area.buffer(50, 4)
        self.f, self.auxiliares, self.sem_geometria, self._gs = {}, {n: [] for n in AUX}, [], {}
        for n, i in self.est["camadas"].items():
            c, d = self._camada(i), self.modelo["camadas"].get(n)
            if d is None:
                continue
            t, campos = self._tr(c.crs(), self.est["crs"]), c.fields().names()
            for f in c.getFeatures():
                k = f'{d["letra"]}{"" if d["letra"] == "D" else d["geom"]}{f.id()}'
                if not f.hasGeometry() or f.geometry().isEmpty():
                    if d["letra"]:
                        self.sem_geometria.append(k)
                    continue
                g = QgsGeometry(f.geometry())
                g.transform(t)
                if not g.boundingBox().intersects(perto.boundingBox()) or not g.intersects(perto):
                    continue
                at = {a["nome"]: limpo(f[a["nome"]]) for a in d["atributos"] if a["nome"] in campos}
                if d["geom"] == "p":
                    p = [(q.x(), q.y()) for q in (g.asMultiPoint() if g.isMultipart() else [g.asPoint()])]
                elif d["geom"] == "l":
                    p = [[(q.x(), q.y()) for q in x] for x in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]) if len(x) > 1]
                else:
                    p = partes_area(g)
                if not p:
                    continue
                if not d["letra"]:
                    if n in self.auxiliares:
                        self.auxiliares[n] += [(q, at) for q in p] if d["geom"] == "p" else p
                    continue
                m = p[0] if d["geom"] == "p" else [max(p, key=comprimento)] if d["geom"] == "l" else max(p, key=lambda a: poligono(a).area())
                self.f[k] = dict(cam=n, letra=d["letra"], g=d["geom"], fid=f.id(), id=limpo(f["id"]) if "id" in campos else None, geom=m, partes=len(p), at=at,
                                 m=comprimento(m[0]) if d["geom"] == "l" else 0)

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
        s = dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, feicoes=dict(collections.Counter(f["cam"] for f in self.f.values())),
                 km_drenagem=round(sum(f["m"] for f in self.f.values() if f["letra"] == "D") / 1000, 2), camadas_revisao=sorted(self.est["revisao"]),
                 flags=sum(x["sit"] == "flag" for x in ap), a_triar=len(self._abertos()), descartados=sum(x["sit"] == "descartado" for x in ap), janelas=j["total"],
                 janelas_por_ver=j["por_ver"], atributos_por_ver=len(self._por_ver()), checagens_feitas=self.est["feitas"])
        if len(self.est["revisao"]) < 3:
            s["aviso"] = "Faltam camadas aux_revisao no projeto e no banco; veja criar_camadas_revisao(caminho)."
        if self.est["camadas"] and not self.f:
            s["sem_feicoes"] = "As camadas do banco não estão abertas neste projeto (ou a área está vazia): chame definir() de novo; as decisões tomadas continuam."
        if not self.est["mdt"]:
            s["sem_mdt"] = "Sem MDT não há conferência de relevo: use usar_mdt()."
        if self._aviso_teste():
            s["teste"] = self._aviso_teste()
        return s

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
        """Tudo o que não depende de imagem nem de internet: geometria, rede, polígonos, mínimos, atributos, curvas e, com MDT, relevo."""
        self._carrega()
        self._novos = []
        self._ch_geometria()
        self._ch_rede()
        self._ch_feicoes()
        self._ch_atributos()
        self._ch_curvas()
        self._ch_relevo()
        self._ch_duvidas()
        r = self._entra(self._codigos("G", "R", "P", "A", "N", "C") | {"Q01"})
        self._feito("regras")
        if self.est["mdt"]:
            self._feito("relevo")
        self._guardar("verificar", **{k: r[k] for k in ("erros", "a_confirmar")})
        return dict(feicoes=len(self.f), **r)

    def medir(self):
        """Compara com a imagem e com os vales do MDT: linha fora da mata ciliar, água com cor de terra, vale com mata sem drenagem. Tudo vai para a triagem."""
        self._novos = []
        self._ch_imagem()
        self._ch_vales()
        r = self._entra(self._codigos("I") | {"F04"})
        self._feito("imagem")
        self._guardar("medir", **{k: r[k] for k in ("erros", "a_confirmar")})
        return r

    def comparar_ana(self, rios=None, campo="NORIOCOMP", massas=None, fonte=None):
        """Compara nomes e completude com a base da ANA ou outra fonte. Sem argumentos, baixa os rios e as massas d'água da área.

        fonte: "ANA", "IBGE", "carta antiga"...; obrigatória se a camada não for a da ANA. Chame uma vez por fonte: em cada trecho, o nome
        do banco é comparado com o da fonte de maior prioridade (oficial, carta antiga, não oficial). OpenStreetMap é recusado.

        rios, massas: camadas abertas no projeto ou caminhos de arquivo, quando o servidor não responde. Serve também para vetor de carta antiga (campo = coluna do nome).
        """
        def abre(ref, servico, nome, arq):
            if ref is None:
                u = self._consulta(servico, 500)
                try:
                    b = busca(u)
                    if "features" not in json.loads(b):
                        raise ValueError(b[:200])
                except Exception as x:
                    return None, dict(erro=f"O servidor da ANA não respondeu ({x}).", abra_no_navegador=u, depois="salve como .geojson e passe o caminho")
                with open(self._arq(arq), "wb") as f:
                    f.write(b)
                ref = self._arq(arq)
            if isinstance(ref, str) and os.path.exists(ref):
                c = QgsVectorLayer(ref, nome, "ogr")
                if not c.isValid():
                    return None, dict(erro=f"Não consegui abrir {ref}.")
                QgsProject.instance().addMapLayer(c)
                return c, None
            return self._camada(ref), None
        if not fonte:
            if rios is not None and campo.lower() != "noriocomp":
                return dict(erro='Diga a fonte: "IBGE", "carta antiga"... Ela define a prioridade do nome.')
            fonte = "ANA"
        c, erro = abre(rios, ANA, "ANA: rios (revisão)", "ana_rios.geojson")
        if erro:
            return erro
        if e_osm(c) or re.search(r"(?<![a-z])osm(?![a-z])|openstreetmap", fonte, re.I):
            return dict(erro=SO_CONSULTA)
        campo = next((n for n in c.fields().names() if n.lower() == campo.lower()), None)
        if not campo and c.featureCount():
            return dict(erro="Campo do nome não encontrado.", campos=c.fields().names())
        self._novos = []
        if not self.nos:
            self._monta_nos()
        self._ch_ana(c, campo, fonte)
        erro2 = None
        if massas is not None or fonte == "ANA":
            d, erro2 = abre(massas, ANA_MASSAS, "ANA: massas d'água (revisão)", "ana_massas.geojson")
            if not erro2:
                self._ch_massas_ana(d)
        guarda = self.est.setdefault("ap_fontes", {})  # cada fonte troca só o que ela mesma apontou
        guarda[fonte] = self._novos
        self._novos = [dict(x) for l in guarda.values() for x in l]
        self._ch_nomes()
        r = self._entra({"F01", "F02", "F03"})
        self._feito("ana")
        self._guardar("comparar_ana", rios=c.featureCount(), **{k: r[k] for k in ("erros", "a_confirmar")})
        return dict(rios=c.featureCount(), aviso_massas=erro2, **r)

    # ============================================================= triagem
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

    def _lista(self, curvas=False):
        out = [(k, f["letra"], f["g"], f["geom"]) for k, f in self.f.items() if f["letra"] != "C" and f["letra"] != "D"]
        out += [(k, "D", "l", f["geom"]) for k, f in self.f.items() if f["letra"] == "D"]
        return ([(f'{f["fid"]}:{f["at"].get("cota")}', "C", "l", f["geom"]) for f in self.f.values() if f["letra"] == "C"] if curvas else []) + out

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

    def triagem(self, pagina=1, ns=None, colunas=3, linhas=3, px=460, base="imagem"):
        """Painel com os apontamentos a confirmar, um por quadro, com o alvo em amarelo. Olhe e chame confirmar() ou descartar().

        base="mdt" mostra o relevo sombreado com as curvas, útil para os códigos C.
        """
        l = [[x] for x in self.est["ap"] if x["n"] in ns] if ns else self._abertos()
        k = colunas * linhas
        lote = l[(pagina - 1) * k: pagina * k]
        if not lote:
            return dict(a_triar=0)
        tot = QImage(px * colunas, px * math.ceil(len(lote) / colunas), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        im = self._camada(self.est["imagem"])
        for i, g in enumerate(lote):
            x, ox, oy = g[0], (i % colunas) * px, (i // colunas) * px
            rel = x["cod"][0] == "C"
            c, lado = self._centro(x), 700.0 if rel or x["cod"] in ("I01", "F02") else 350.0
            pts = [q for k2 in x["fs"][:1] if k2 in self.f and self.f[k2]["g"] == "a" for q in self.f[k2]["geom"][0]] if x["cod"] in ("I02", "P02", "P03", "P05", "P12") else x["geom"] if x["tipo"] != "p" else []
            if pts:
                xs, ys = [q[0] for q in pts], [q[1] for q in pts]
                c, lado = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), min(3000.0, max(200.0, 1.25 * max(max(xs) - min(xs), max(ys) - min(ys))))
            q = imagem_de(self.grade.sombra(c[0], c[1], lado, px)) if base == "mdt" else self._render(c[0], c[1], lado, px, [im])
            P.drawImage(ox, oy, q)
            self._desenha(P, self._lista(rel), c, lado, px, ox, oy, grosso=1.5)
            self._alvo(P, x, c, lado, px, ox, oy)
            P.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            caixa_texto(P, ox, oy, px, 18, f"n {x['n']}  {x['cod']}  {lado:.0f} m", "#ffe600", 255)
            P.setPen(QPen(QColor("black"), 3))
            P.drawRect(QRectF(ox, oy, px, px))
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

    def apontar_atributo(self, feicao, campo, descricao):
        """Flag de atributo que não bate com a imagem, no meio da feição."""
        if feicao not in self.f or campo not in self.f[feicao]["at"]:
            return dict(erro="Feição ou campo não existe.")
        return self.apontar(f"{campo}: {descricao}", ponto=self._meio(feicao), feicoes=[feicao], campo=campo)

    # ============================================================== visão
    def ver(self, janela=None, centro=None, lado=None, base="imagem", vetor=True, ids=True, curvas=False, px=1200):
        """Desenha a vista e devolve o arquivo para OLHAR. Réguas de 100 em 100 pixels.

        janela: código de janelas(), ou centro=(x, y) em UTM e lado em metros. base: "imagem", "mdt" ou uma camada do projeto (carta antiga).
        Ciano drenagem com seta, azul água, amarelo ilha, vermelho barragem, rosa elemento, laranja curva. Flags já feitas em branco.
        """
        if janela:
            j = self.janelas()["centros"]
            if janela not in j:
                return dict(erro=f"Janela {janela} não existe.")
            centro = j[janela]
        lado = lado or self.est.get("lado") or 0.032 * self.escala
        q = imagem_de(self.grade.sombra(centro[0], centro[1], lado, px)) if base == "mdt" else self._render(centro[0], centro[1], lado, px, [self._camada(self.est["imagem"] if base == "imagem" else base)])
        nome = f"vista_{janela or f'{centro[0]:.0f}_{centro[1]:.0f}_{lado:.0f}'}" + ("" if base == "imagem" else "_" + re.sub(r"\W", "", str(base))[:12])
        if vetor:
            P = QPainter(q)
            P.setPen(QPen(QColor("white"), 1.5))
            for x in self.est["ap"]:
                c = self._centro(x)
                if x["sit"] == "flag" and abs(c[0] - centro[0]) < lado / 2 and abs(c[1] - centro[1]) < lado / 2:
                    P.drawEllipse(QPointF((c[0] - centro[0] + lado / 2) * px / lado, (centro[1] + lado / 2 - c[1]) * px / lado), 16, 16)
            P.end()
        arq, vis = self._tela(q, self._lista(curvas) if vetor else [], centro, lado, px, nome, ids)
        return dict(arquivo=arq, vista=nome, metros_por_pixel=round(lado / px, 3), feicoes={k: self._curto(k) for k in vis if k in self.f})

    def _curto(self, k):
        a = self.f[k]["at"]
        return " ".join(x for x in (a.get("nome") or "-", f't{a.get("tipo")}', f'r{a["regime"]}' if "regime" in a else "", f's{a["situacao_em_poligono"]}' if "situacao_em_poligono" in a else "",
                                    f'm{a["material_construcao"]}' if "material_construcao" in a else "") if x)

    def _por_ver(self):
        return [k for k, f in self.f.items() if f["letra"] != "C" and k not in set(self.est["atributos_vistos"])]

    def ver_atributos(self, pagina=1, ids=None, lado=200.0, colunas=5, linhas=4, px=330):
        """Painel com uma feição por quadro e os valores do banco escritos em cima, para comparar com a imagem.

        t tipo, r regime (sempre 0, desconhecido), s situação em polígono, m material da barragem.
        """
        l = list(ids or [k for k, f in self.f.items() if f["letra"] != "C"])
        n = colunas * linhas
        lote = l[(pagina - 1) * n: pagina * n]
        im = self._camada(self.est["imagem"])
        tot = QImage(px * colunas, px * max(1, math.ceil(len(lote) / colunas)), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, k in enumerate(lote):
            ox, oy, c, la, f = (i % colunas) * px, (i // colunas) * px, self._meio(k), lado, self.f[k]
            if f["g"] == "a":
                b = self._geo(k).boundingBox()
                c, la = (b.center().x(), b.center().y()), min(3000.0, max(lado, 1.25 * max(b.width(), b.height())))
            P.drawImage(ox, oy, self._render(c[0], c[1], la, px, [im]))
            self._desenha(P, [(k, f["letra"], f["g"], f["geom"])], c, la, px, ox, oy, ids=False, grosso=1)
            P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
            caixa_texto(P, ox, oy, px, 16, f"{k} {self._curto(k)}", "#ffe600", 255)
            P.setPen(QPen(QColor("black"), 2))
            P.drawRect(QRectF(ox, oy, px, px))
        P.end()
        arq = self._arq(f"atributos_{pagina}.jpg")
        tot.save(arq, "JPG", 88)
        return dict(arquivo=arq, feicoes={k: ", ".join(f"{a} {self._v(k, a)}" for a in ("nome", "tipo", "regime", "situacao_em_poligono", "material_construcao", "situacao_fisica") if a in self.f[k]["at"]) for k in lote},
                    paginas=math.ceil(len(l) / n))

    def atributos_vistos(self, feicoes):
        """Registra as feições cujos atributos você comparou com a imagem."""
        self.est["atributos_vistos"] = sorted(set(self.est["atributos_vistos"]) | set(feicoes))
        self._guardar()
        return dict(por_ver=self._por_ver()[:40])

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
        s = self.situacao()
        pend = {k: s[k] for k in ("a_triar", "janelas_por_ver", "atributos_por_ver") if s[k]}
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
            c.beginEditCommand("Agente revisor de hidrografia")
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
        return dict(flags=dict(feitas), total=sum(feitas.values()), substituidas=tirou, salvo=salvar, pendencias=pend, hidrografia_intacta=intacta,
                    mudou_desde_o_inicio=antes != self.est["impressao"], relatorio=self.relatorio())

    def relatorio(self):
        """relatorio_revisao.md na pasta de trabalho."""
        s, ap = self.situacao(), self.est["ap"]
        n = sum(f["letra"] != "C" for f in self.f.values())
        im = QgsProject.instance().mapLayer(self.est["imagem"] or "")
        t = ["# Relatório da revisão de hidrografia", ""] + ([f"**{self._aviso_teste()}**", ""] if self._aviso_teste() else []) + [
             f'Imagem: {im.name() if im else "não está aberta no projeto"}. Fontes de nome: {", ".join(self.est.get("nomes_fontes", {})) or "nenhuma"}.', f'Modelo: {s["modelo"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}. Área: {dec(self._area().area() / 1e6)} km².',
             f'Drenagem revisada: {dec(s["km_drenagem"], 2)} km. Janelas olhadas: {s["janelas"] - s["janelas_por_ver"]} de {s["janelas"]}. Feições com atributos comparados à imagem: {n - s["atributos_por_ver"]} de {n}.',
             f'Checagens feitas: {", ".join(s["checagens_feitas"]) or "nenhuma"}. MDT: ' + (", ".join(x["arquivo"].replace("\\", "/").split("/")[-1] for x in (self.est["mdt"] or {}).get("arquivos", [])) or "não informado") + ".",
             "As camadas de hidrografia não foram alteradas pelo revisor.", "", "## Flags", "", "| Nº | Camada | Código | Feição | O que está errado | Como foi achado |", "|---|---|---|---|---|---|"]

        def como(x):
            return "visto na imagem" if x["origem"] == "olho" else "regra" if x["grav"] == "erro" else "indicado por regra, conferido na imagem" if x["sit"] == "flag" else "regra, sem conferência"
        for x in ap:
            if x["sit"] != "descartado":
                d = x["desc"].replace("|", "/")
                t.append(f'| {x["n"]} | aux_revisao_{x["tipo"]} | {x["cod"]} | {", ".join(x["fs"][:8])} | {"Confirmar: " if x["sit"] == "triar" else ""}{d} | {como(x)} |')
        fora = [x for x in ap if x["sit"] == "descartado"]
        t += ["", "Código da feição: D drenagem, M massa d'água, I ilha, B barragem, E elemento hidrográfico, S sumidouro ou vertedouro, X infraestrutura, C curva; depois p, l ou a (geometria) e o fid.",
              "Erros de atributo da mesma feição ficam juntos num ponto só na camada.", "", "## Indicações descartadas", ""]
        t += [f'- {x["cod"]}, {", ".join(x["fs"][:4]) or "-"}: {x["desc"]}. Motivo: {x["motivo"]}' for x in fora] or ["Nenhuma."]
        t += ["", "## Observações das janelas", ""] + ([f"- {k}: {v}" for k, v in self.est["vistas"].items() if v != "conferida"] or ["Nenhuma."])
        with open(self._arq("relatorio_revisao.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return self._arq("relatorio_revisao.md")
