# -*- coding: utf-8 -*-
"""Revisor de ferrovia: confere vetores e atributos e só escreve flags em aux_revisao_p, _l e _a.

A camada de ferrovias é aberta apenas para leitura. Nada aqui chama startEditing() nela.
"""
import collections
import datetime
import difflib
import hashlib
import json
import math
import os
import re
import uuid

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils,
    QgsFeature, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle,
    QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes, NULL)
from qgis.PyQt.QtCore import QMetaType, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF

from . import checagens as C
from . import fontes as F
from . import nomes as N
from . import obras as O
from .fonte import Fonte
from .imagem import Imagem, _texto
from .duvidas import Duvidas

AQUI = os.path.dirname(os.path.abspath(__file__))
CAMADA = "infra_ferrovia_l"
GEO = "EPSG:4674"
MARCA = "ferrovia_rev"
TIPOS = {"p": "Point", "l": "LineString", "a": "Polygon"}


def _json(nome):
    with open(os.path.join(AQUI, "dados", nome), encoding="utf-8") as f:
        return json.load(f)


def _limpo(v):
    return None if v is None or v == NULL else v


class Revisor(Duvidas, Imagem, Fonte):
    """Uma revisão: uma área, uma imagem, uma camada de ferrovias. O estado fica na pasta."""

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = _json("parametros.json"), _json("modelo_ferrovia.json")
        self.empresas = {k: v for k, v in _json("concessionarias.json").items() if isinstance(v, dict)}
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, vias=None, revisao={}, modelo="2.0", moldura=True, subfase=None, resumo_vias=None,
                        ap=[], prox=1, vistas={}, atributos_vistos=[], obras_vistas=[], dnit=None, brigas=[], registro=[],
                        teste=False, cartas=[], entorno=[], consultas=[], faixas_vistas=[])
        self.vias = {}
        self._cache = None
        if os.path.exists(self._arq("revisao.json")):
            with open(self._arq("revisao.json"), encoding="utf-8") as f:
                self.est.update(json.load(f))
            self.escala = escala or self.est.get("escala", self.escala)
            if self.est["vias"] and QgsProject.instance().mapLayer(self.est["vias"]):
                self._carrega()

    # ============================================================== estado
    def _arq(self, nome):
        return os.path.join(self.pasta, nome)

    def _guardar(self, acao=None, **dados):
        if acao:
            self.est["registro"].append(dict(hora=datetime.datetime.now().isoformat(timespec="seconds"), acao=acao, **dados))
        self.est["escala"] = self.escala
        tmp = self._arq("revisao.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.est, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self._arq("revisao.json"))

    @property
    def modelo(self):
        return self.modelos[self.est["modelo"]]

    def minimo(self, nome):
        return self.par[nome]["valor"] * self.escala / 1000.0

    def _camada(self, ref):
        if hasattr(ref, "id"):
            return ref
        p = QgsProject.instance()
        l = [p.mapLayer(ref)] if ref and p.mapLayer(ref) else p.mapLayersByName(ref or "")
        if not l and ref and os.path.splitext(str(ref))[1]:  # veio o caminho do arquivo em vez do nome da camada
            alvo = os.path.normcase(os.path.abspath(str(ref)))
            l = [c for c in p.mapLayers().values() if os.path.normcase(os.path.abspath(c.source().split("|")[0])) == alvo]
            l = l if len(l) == 1 else []
        if not l:
            raise ValueError(f"Camada não encontrada no projeto: {ref}. Abertas: " + ", ".join(sorted(c.name() for c in p.mapLayers().values())[:30]))
        return l[0]

    def _tr(self, de, para):
        de, para = (QgsCoordinateReferenceSystem(x) if isinstance(x, str) else x for x in (de, para))
        return QgsCoordinateTransform(de, para, QgsProject.instance())

    def _area(self):
        g = QgsGeometry.fromWkt(self.est["area"]).densifyByDistance(0.0005)
        g.transform(self._tr(GEO, self.est["crs"]))
        return g

    def _prepara_area(self):
        if self._cache is None:
            a = self._area()
            m = QgsGeometry.createGeometryEngine(a.constGet())
            m.prepareGeometry()
            self._cache = (a, m, QgsGeometry(a.constGet().boundary()))
        return self._cache

    def _dentro(self, p):
        g = QgsGeometry.fromPointXY(QgsPointXY(*p))  # a variável segura a geometria enquanto o motor a lê
        return self._prepara_area()[1].contains(g.constGet())

    def _borda(self, p):
        return self._prepara_area()[2].distance(QgsGeometry.fromPointXY(QgsPointXY(*p)))

    # ============================================================ preparo
    def definir(self, vias=CAMADA, imagem=None, area=None, subfase_id=None, teste=False):
        """Diz o que revisar.

        vias, imagem: nome ou id da camada. area: nome da camada de moldura (usa a seleção, se houver),
        [xmin, ymin, xmax, ymax] em graus, ou "tela". Com "tela" não há moldura: ponta na beirada da tela não é erro.
        subfase_id: número da subfase, se o projeto usar; vai para o campo da flag.
        A imagem é a que o operador carregou: arquivo local ou WMS, a mesma da extração. Google e outros mapas de internet são
        recusados; teste=True os aceita só para teste, e o relatório avisa.
        """
        if imagem:
            i = self._camada(imagem)
            erro = F.recusa_imagem(i, teste)
            if erro:
                return dict(erro=erro)
        elif not self.est["imagem"]:
            return dict(erro="Diga qual é a imagem: a ortoimagem local ou o WMS que o operador carregou no projeto. Se não há nenhuma, pare e peça a ele.", imagens_no_projeto=F.candidatas())
        c = self._camada(vias)
        nomes = {f.name() for f in c.fields()}
        falta = [a["nome"] for a in self.modelos["1.4"]["atributos"] if a["nome"] not in nomes]
        if falta:
            return dict(erro="A camada de ferrovias não segue a EDGV Topo 1.4 nem 2.0.", campos_ausentes=falta)
        # reabrir o banco em outro projeto muda o id da camada, mas a revisão é a mesma
        if c.id() != self.est["vias"] and c.source() != self.est.get("fonte"):
            self.est.update(ap=[], prox=1, vistas={}, atributos_vistos=[], obras_vistas=[], revisao={}, brigas=[], consultas=[], faixas_vistas=[])
        self.est.update(vias=c.id(), fonte=c.source(), modelo="2.0" if "limite_legal" in nomes else "1.4")
        if imagem:
            self.est.update(imagem=i.id(), teste=F.imagem_publica(i))
        if subfase_id is not None:
            self.est["subfase"] = int(subfase_id)
        if area is not None:
            if isinstance(area, str) and area == "tela":
                from qgis.utils import iface
                g = QgsGeometry.fromRect(iface.mapCanvas().extent())
                g.transform(self._tr(iface.mapCanvas().mapSettings().destinationCrs(), GEO))
            elif isinstance(area, (list, tuple)):
                g = QgsGeometry.fromRect(QgsRectangle(*area))
            else:
                m = self._camada(area)
                g = QgsGeometry.unaryUnion([f.geometry() for f in (list(m.selectedFeatures()) or list(m.getFeatures()))])
                g.transform(self._tr(m.crs(), GEO))
            if g.isEmpty():
                return dict(erro="Área vazia.")
            x = g.centroid().asPoint()
            self.est.update(crs=f"EPSG:{(31960 if x.y() < 0 else 31954) + int((x.x() + 180) // 6) + 1}", area=g.asWkt(12), moldura=not (isinstance(area, str) and area == "tela"))
        if not self.est["area"]:
            return dict(erro="Informe a area.")
        self._cache = None
        self._acha_revisao()
        self._carrega()
        self.est["resumo_vias"] = self._resumo()
        self._guardar("definir", vias=c.name(), modelo=self.est["modelo"], feicoes=len(self.vias))
        return self.situacao()

    def _acha_revisao(self):
        """aux_revisao_p, _l e _a do mesmo banco das vias; se não estiverem no projeto, abre."""
        p, v = QgsProject.instance(), self._camada(self.est["vias"])
        fonte = v.source().split("|")[0]
        for s in "pla":
            nome = f"aux_revisao_{s}"
            l = p.mapLayersByName(nome)
            mesmo = [c for c in l if c.source().split("|")[0] == fonte]
            c = (mesmo or l or [None])[0] if v.providerType() != "ogr" else (mesmo or [None])[0]
            if c is None and v.providerType() == "ogr" and os.path.exists(fonte):
                c = QgsVectorLayer(f"{fonte}|layername={nome}", nome, "ogr")
                if c.isValid():
                    p.addMapLayer(c)
                else:
                    c = (l or [None])[0]
            if c is not None:
                self.est["revisao"][s] = c.id()

    def criar_camadas_revisao(self, caminho):
        """Só para banco sem as camadas de revisão: cria aux_revisao_p, _l e _a num GeoPackage novo, à parte."""
        if os.path.exists(caminho):
            return dict(erro="O arquivo já existe.")
        T, campos = QMetaType.Type, QgsFields()
        for n, t in (("id", T.QString), ("geocodigo", T.QString), ("descricao", T.QString), ("subfase_id", T.Int), ("corrigido", T.Int),
                     ("justificativa", T.QString), ("observacao", T.QString)):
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
        """Lê as vias da área, com 300 m em volta para enxergar as ligações. Aqui a posição não é arredondada."""
        c = self._camada(self.est["vias"])
        t, a = self._tr(c.crs(), self.est["crs"]), self._area()
        campos = [x["nome"] for x in self.modelo["atributos"]]
        ret = self._tr(self.est["crs"], c.crs()).transformBoundingBox(a.boundingBox().buffered(300))
        self.vias, self.sem_geometria = {}, []
        tem_id = "id" in c.fields().names()
        for f in c.getFeatures():
            if not f.hasGeometry() or f.geometry().isEmpty():
                self.sem_geometria.append(f.id())
                continue
            if not f.geometry().boundingBox().intersects(ret):
                continue
            g = QgsGeometry(f.geometry())
            g.transform(t)
            partes = [p for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]) if len(p) > 1]
            if partes:
                p = max(partes, key=len)
                self.vias[f.id()] = dict(pts=[(q.x(), q.y()) for q in p], partes=len(partes), id=_limpo(f["id"]) if tem_id else None, at={k: _limpo(f[k]) for k in campos})

    def _resumo(self):
        """Impressão digital da camada de vias inteira (geometria e atributos), para provar que nada mudou."""
        h = hashlib.sha256()
        for f in sorted(self._camada(self.est["vias"]).getFeatures(), key=lambda f: f.id()):
            h.update(repr((f.id(), [None if _limpo(x) is None else str(x) for x in f.attributes()])).encode("utf-8"))
            h.update(bytes(f.geometry().asWkb()))
        return h.hexdigest()

    def situacao(self):
        """Onde a revisão está e o que falta."""
        j = self.janelas()
        ap = self.est["ap"]
        ids = self._na_area()
        s = dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, vias=len(ids),
                 km=round(sum(C.comprimento(self.vias[f]["pts"]) for f in ids) / 1000, 2),
                 camadas_revisao=sorted(self.est["revisao"]), flags=sum(x["sit"] == "flag" for x in ap), a_triar=len(self._abertos()),
                 descartados=sum(x["sit"] == "descartado" for x in ap), janelas=j["total"], janelas_por_ver=j["por_ver"],
                 atributos_por_ver=len(set(ids) - set(self.est["atributos_vistos"])),
                 obras=len(self._obras_na_area()), obras_por_ver=len(set(self._obras_na_area()) - set(self.est.get("obras_vistas", []))),
                 faixas_por_ver=len(set(ids) - set(self.est["faixas_vistas"])))
        if self.est["teste"]:
            s["teste"] = "Imagem de internet: só teste, não serve para produção."
        if len(self.est["revisao"]) < 3:
            s["aviso"] = "Faltam camadas aux_revisao no projeto e no banco; veja criar_camadas_revisao(caminho)."
        if self.sem_geometria:
            s["feicoes_sem_geometria"] = self.sem_geometria[:50]
        return s

    def _na_area(self):
        a = self._prepara_area()[1]
        out = []
        for f, v in self.vias.items():
            g = QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in v["pts"]])
            if a.intersects(g.constGet()):
                out.append(f)
        return out

    # ======================================================= apontamentos
    @staticmethod
    def _centro(x):
        if x["tipo"] == "p":
            return tuple(x["geom"])
        if x["tipo"] == "l":
            return C.meio(x["geom"])
        p = x["geom"][:-1]
        return (sum(q[0] for q in p) / len(p), sum(q[1] for q in p) / len(p))

    def _entra(self, novos, familia):
        """Troca os apontamentos da família (letra do código) mantendo o que já foi decidido na triagem."""
        def ch(x):
            c = self._centro(x)
            return (x["cod"], tuple(sorted(x["vias"])), x.get("campo"), round(c[0] / 5), round(c[1] / 5))
        velhos = {ch(x): x for x in self.est["ap"] if x["cod"][0] in familia and x["origem"] == "regra"}
        self.est["ap"] = [x for x in self.est["ap"] if x["cod"][0] not in familia or x["origem"] != "regra"]
        for x in novos:
            v = velhos.get(ch(x))
            x = dict(x, geom=[list(q) for q in x["geom"]] if x["tipo"] != "p" else list(x["geom"]), origem="regra")
            if v:
                x.update(n=v["n"], sit=v["sit"], motivo=v.get("motivo"))
            else:
                x.update(n=self.est["prox"], sit="flag" if x["grav"] == "erro" else "triar")
                self.est["prox"] += 1
            self.est["ap"].append(x)

    def _camadas_com_duvida(self):
        return [("infra_ferrovia_l", self._camada(self.est["vias"]))]

    def verificar(self):
        """Todas as checagens que não dependem da imagem: linha, rede, mínimos, regras oficiais e nomes."""
        self._carrega()
        ap = C.geometria(self.vias, self.par)
        ids = collections.defaultdict(list)
        for f, v in self.vias.items():
            if v["id"] is not None:
                ids[str(v["id"])].append(f)
        for l in ids.values():
            if len(l) > 1:
                for f in l[1:]:
                    ap.append(dict(cod="G07", grav="erro", tipo="p", geom=C.meio(self.vias[f]["pts"]), vias=[f, l[0]], desc=f"id: repetido nas feições {l[0]} e {f}; cada feição precisa do seu"))
        ap += C.rede(self.vias, self.par, self.escala, self._dentro, self._borda, self.est["moldura"])
        ap += self._atributos() + C.continuidade(self.vias, self._dentro, self.par, self.escala)
        area = set(self._na_area())
        ap = [x for x in ap if not x["vias"] or set(x["vias"]) & area and (x["tipo"] != "p" or self._borda(x["geom"]) < 30 or self._dentro(x["geom"]))]
        ap += [dict(cod="Q01", grav="confirmar", tipo="p", geom=p, vias=[f], desc=f"Dúvida do executor: {x}") for _, f, p, x in self._duvidas_do_executor()]
        self._entra(ap, "GRAQ")
        self._guardar("verificar", apontamentos=len(ap))
        c = collections.Counter((x["cod"], x["grav"]) for x in ap)
        return dict(vias=len(area), erros=sum(x["grav"] == "erro" for x in ap), a_confirmar=sum(x["grav"] != "erro" for x in ap),
                    por_codigo={f"{k} {g}": n for (k, g), n in sorted(c.items())}, sem_geometria=self.sem_geometria[:50])

    def _atributos(self):
        T = dict(varchar=QMetaType.Type.QString, smallint=QMetaType.Type.Int, integer=QMetaType.Type.Int, real=QMetaType.Type.Double)
        campos = QgsFields()
        for a in self.modelo["atributos"]:
            campos.append(QgsField(a["nome"], T[a["tipo"].split("(")[0]]))
        ctx = QgsExpressionContext()
        ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(None))
        ctx.setFields(campos)
        exprs = [(r, QgsExpression(r["regra"])) for r in self.modelo["regras"]]
        out = []

        def ap(cod, grav, f, campo, desc):
            out.append(dict(cod=cod, grav=grav, tipo="p", geom=C.meio(self.vias[f]["pts"]), vias=[f], desc=desc, campo=campo))

        M, vizinhas = C.Malha(self.vias), collections.defaultdict(set)
        for l in M.liga:
            for a, _ in l:
                vizinhas[a] |= {b for b, _ in l if b != a}
        usados = collections.Counter(v["at"].get("nome") for v in self.vias.values() if v["at"].get("nome"))
        for f, v in self.vias.items():
            at, ruins = v["at"], set()
            for a in self.modelo["atributos"]:
                k, x = a["nome"], at.get(a["nome"])
                if a["obrigatorio"] and x in (None, ""):
                    ap("A01", "erro", f, k, f"{k}: obrigatório e está vazio")
                    ruins.add(k)
                elif a.get("valores") and x is not None and str(x) not in a["valores"]:
                    ap("A01", "erro", f, k, f"{k}: {'9999 (a preencher)' if x == 9999 else f'valor {x} fora do domínio'}")
                    ruins.add(k)
            q = QgsFeature(campos)
            for i, c in enumerate(campos):
                q.setAttribute(i, at.get(c.name()) if at.get(c.name()) is not None else NULL)
            ctx.setFeature(q)
            for r, x in exprs:
                if r["atributo"] in ruins or "tipo" in ruins and re.search(r"\btipo\b", r["regra"]):
                    continue
                if x.evaluate(ctx) and not x.hasEvalError():
                    raro = "incomum" in r["tipo_estilo"].lower()
                    d = r["descricao"].replace(" - ", ": ", 1).replace("Atributo incorreto para este tipo", f'valor {C._v(at.get(r["atributo"]))} incorreto para tipo {at.get("tipo")}')
                    ap("A02", "confirmar" if raro else "erro", f, r["atributo"], d)
            # coerência que as regras oficiais não cobrem
            for k in ("situacao_fisica", "nr_linhas", "eletrificada", "bitola"):
                if at.get(k) == 0:
                    ap("A03", "confirmar", f, k, f"{k}: 0 (desconhecido); as fontes ou a imagem não dizem?")
            if at.get("visivel") == 2:
                ap("A03", "confirmar", f, "visivel", "visivel: Não; a ferrovia não sairá na carta")
            ev, pr = at.get("tipo_elemento_viario"), at.get("posicao_relativa")
            if ev in (101, 102) and pr != 6:
                ap("A03", "erro", f, "posicao_relativa", f"posicao_relativa: {C._v(pr)} em túnel; o certo é subterrâneo (6)")
            elif ev in (201, 202, 203, 204, 205, 301, 302) and pr == 6:
                ap("A03", "erro", f, "posicao_relativa", "posicao_relativa: subterrâneo (6) em ponte ou viaduto")
            elif ev in (201, 202, 203, 204, 205, 301, 302) and pr != 3:
                ap("A03", "erro", f, "posicao_relativa", f"posicao_relativa: {C._v(pr)} em {O.nome_tipo(ev)}; o certo é elevado (3)")
            elif ev == 97 and pr in (3, 6) and at.get("tipo") == 7:
                ap("A03", "confirmar", f, "posicao_relativa", f"posicao_relativa: {pr}, sem ponte, viaduto nem túnel")
            mat = at.get("material_construcao_elemento_viario")
            if ev in O.OBRAS and mat == 97:
                ap("A07", "erro", f, "material_construcao_elemento_viario", f"material_construcao_elemento_viario: não se aplica (97) em {O.nome_tipo(ev)}")
            elif ev in O.PONTES + O.VIADUTO and mat == 0:
                ap("A07", "confirmar", f, "material_construcao_elemento_viario", f"material_construcao_elemento_viario: 0 (desconhecido) em {O.nome_tipo(ev)}; a imagem mostra concreto ou metal?")
            emp = at.get("concessionaria")
            if emp:
                nomes = sorted({x["nome"] for x in self.empresas.values() if x.get("nome")})
                if emp not in nomes:
                    p = max(nomes, key=lambda x: difflib.SequenceMatcher(None, x.lower(), emp.lower()).ratio())
                    ap("N03", "confirmar", f, "concessionaria", f"concessionaria: {emp} não está na lista de concessionárias; seria {p}?")
                elif at.get("jurisdicao") != 1:
                    ap("A03", "confirmar", f, "jurisdicao", f"jurisdicao: {C._v(at.get('jurisdicao'))}, mas a concessão da {emp} é federal (1)")
            if at.get("tipo") == 7 and at.get("administracao") == 0:
                ap("A03", "confirmar", f, "administracao", "administracao: 0 (desconhecida); no DNIT há concessionária para esta linha?")
            if at.get("tipo") in (5, 8) and any(self.vias[g]["at"].get("tipo") == 7 for g in vizinhas[f]):
                ap("A03", "confirmar", f, "tipo", f"tipo: {at['tipo']}, mas a linha continua como trem (7)")
            m = N.forma(at.get("nome"))
            if m:
                ap("N01", "erro", f, "nome", m)
        for menos, mais in N.parecidos(usados):
            if N.forma(menos):
                continue
            for f, v in self.vias.items():
                if v["at"].get("nome") == menos:
                    ap("N02", "confirmar", f, "nome", f'nome: "{menos}" ({usados[menos]} trechos) parecido com "{mais}" ({usados[mais]}): mesma linha com duas grafias?')
        return [x for x in out if self._dentro(x["geom"])]

    # ============================================================= triagem
    @staticmethod
    def _chave(x):
        """Apontamentos sobre o mesmo atributo da mesma via são uma pergunta só."""
        return (x["vias"][0], x["campo"]) if x.get("campo") and len(x["vias"]) == 1 else x["n"]

    def _abertos(self):
        ja = {self._chave(x) for x in self.est["ap"] if x["sit"] == "flag"}
        curtas = [x["vias"] for x in self.est["ap"] if x["cod"] == "R09" and x["sit"] == "flag"]
        out = collections.OrderedDict()
        for x in self.est["ap"]:
            if x["cod"] == "F02" and x["vias"] in curtas:
                continue  # já vai sair por ser menor que o mínimo
            if x["sit"] == "triar" and self._chave(x) not in ja:
                out.setdefault(self._chave(x), []).append(x)
        return list(out.values())

    def triagem(self, pagina=1, ns=None, colunas=3, linhas=3, px=420):
        """Painel com os apontamentos a confirmar, um por quadro. Olhe a imagem e chame confirmar() ou descartar()."""
        l = [[x] for x in self.est["ap"] if x["n"] in ns] if ns else self._abertos()
        k = colunas * linhas
        lote = [x[0] for x in l[(pagina - 1) * k: pagina * k]]
        juntos = {x[0]["n"]: "; ".join(dict.fromkeys(y["desc"] for y in x)) for x in l}
        if not lote:
            return dict(a_triar=0)
        tot = QImage(px * colunas, px * math.ceil(len(lote) / colunas), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        im = self._camada(self.est["imagem"])
        for i, x in enumerate(lote):
            ox, oy = (i % colunas) * px, (i // colunas) * px
            c, lado = self._centro(x), 70.0
            if x["tipo"] != "p":
                xs, ys = [q[0] for q in x["geom"]], [q[1] for q in x["geom"]]
                c, lado = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), min(600.0, max(70.0, 1.25 * max(max(xs) - min(xs), max(ys) - min(ys))))
            P.drawImage(ox, oy, self._render(c[0], c[1], lado, px, [im]))
            self._desenha(P, c, lado, px, ox, oy, alvo=x)
            P.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            _texto(P, ox, oy, px, 18, f"n {x['n']}  {x['cod']}  {lado:.0f} m", "#ffe600", 255)
            P.setPen(QPen(QColor("black"), 3))
            P.drawRect(QRectF(ox, oy, px, px))
        P.end()
        png = self._arq(f"triagem_{pagina}.png")
        tot.save(png)
        return dict(png=png, paginas=math.ceil(len(l) / k), a_triar=len(l), itens=[dict(n=x["n"], cod=x["cod"], vias=x["vias"], desc=juntos[x["n"]]) for x in lote])

    def _decide(self, ns, sit, motivo):
        ns = {ns} if isinstance(ns, int) else set(ns)
        ch = {self._chave(x) for x in self.est["ap"] if x["n"] in ns}
        ach = [x for x in self.est["ap"] if x["n"] in ns or x["sit"] == "triar" and self._chave(x) in ch]
        for x in ach:
            x.update(sit=sit, motivo=motivo)
        self._guardar("confirmar" if sit == "flag" else "descartar", numeros=sorted(x["n"] for x in ach), motivo=motivo)
        return dict(alterados=len(ach), nao_achados=sorted(ns - {x["n"] for x in ach}), a_triar=len(self._abertos()))

    def confirmar(self, ns, descricao=None, linha=None, vista=None):
        """É erro: vira flag. descricao troca o texto, se você souber dizer melhor o que o corretor deve fazer.

        linha: em ferrovia que falta, os pontos que você leu sobre os trilhos na imagem (pixels de ver(), com vista); a flag passa do
        retângulo para essa linha, em aux_revisao_l.
        """
        ns = [ns] if isinstance(ns, int) else list(ns)
        if linha is not None and (len(ns) != 1 or len(linha) < 2):
            return dict(erro="Com linha, confirme um apontamento por vez e dê dois pontos ou mais.")
        r = self._decide(ns, "flag", "conferido na imagem")
        for x in self.est["ap"]:
            if x["n"] in ns:
                if descricao:
                    x["desc"] = descricao
                if linha is not None:
                    x.update(tipo="l", geom=[list(self._coord(q, vista)) for q in linha])
        self._guardar()
        return r

    def descartar(self, ns, motivo):
        """Não é erro (falso positivo). O motivo vai para o relatório."""
        if not str(motivo or "").strip():
            return dict(erro="Diga o motivo.")
        return self._decide(ns, "descartado", motivo)

    def apontar(self, descricao, ponto=None, linha=None, area=None, vista=None, vias=(), campo=None, cod="V01"):
        """Flag do que você viu na imagem e nenhuma regra pegou. Use um de: ponto, linha ou area.

        Com vista, as coordenadas são pixels do PNG de ver(); sem vista, são UTM.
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
        n = self.est["prox"]
        self.est["prox"] += 1
        self.est["ap"].append(dict(n=n, cod=cod, grav="erro", tipo=t, geom=list(g[0]) if t == "p" else [list(q) for q in g], vias=list(vias), campo=campo,
                                   desc=descricao, sit="flag", origem="olho", motivo="visto na imagem"))
        self._guardar("apontar", n=n, descricao=descricao)
        return dict(n=n)

    def apontar_atributo(self, via, campo, descricao):
        """Flag de atributo que não bate com a imagem, no meio da via."""
        if via not in self.vias or campo not in self.vias[via]["at"]:
            return dict(erro="Via ou campo não existe.")
        return self.apontar(f"{campo}: {descricao}", ponto=C.meio(self.vias[via]["pts"]), vias=[via], campo=campo)

    # ============================================================== visão
    def janelas(self, lado=None):
        """Quadros que cobrem a área; olhe todos."""
        lado = lado or self.est.get("lado", 0.02 * self.escala)
        a, eng, _ = self._prepara_area()
        b = a.boundingBox()
        nx, ny = max(1, math.ceil(b.width() / lado)), max(1, math.ceil(b.height() / lado))
        out = {}
        for j in range(ny):
            for i in range(nx):
                x0, y1 = b.xMinimum() + i * lado, b.yMaximum() - j * lado
                g = QgsGeometry.fromRect(QgsRectangle(x0, y1 - lado, x0 + lado, y1))
                if eng.intersects(g.constGet()):
                    out[f"{chr(65 + j) if j < 26 else 'Z' + str(j)}{i + 1}"] = (round(x0 + lado / 2, 1), round(y1 - lado / 2, 1))
        if self.est.get("lado") != lado:
            self.est.update(lado=lado, vistas={})
        por = [n for n in out if n not in self.est["vistas"]]
        return dict(total=len(out), por_ver=len(por), proximas=por[:12], lado_m=lado, centros=out)

    def ver(self, janela=None, centro=None, lado=None, vetor=True, ids=True, px=1200):
        """Imagem com as vias e o fid de cada uma; devolve o PNG para OLHAR. Réguas de 100 em 100 pixels."""
        if janela:
            j = self.janelas()["centros"]
            if janela not in j:
                return dict(erro=f"Janela {janela} não existe.")
            centro = j[janela]
        lado = lado or self.est.get("lado", 0.02 * self.escala)
        tot = self._render(centro[0], centro[1], lado, px, [self._camada(self.est["imagem"])])
        P = QPainter(tot)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        dentro = self._desenha(P, centro, lado, px, ids=ids) if vetor else []
        a = self._prepara_area()[2]
        meia = lado / 2
        P.setPen(QPen(QColor("white"), 2))
        g = a.intersection(QgsGeometry.fromRect(QgsRectangle(centro[0] - meia, centro[1] - meia, centro[0] + meia, centro[1] + meia)))
        for p in ([] if g.isEmpty() or g.type() != QgsWkbTypes.GeometryType.LineGeometry else g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]):
            for u, v in zip(p, p[1:]):
                P.drawLine(int((u.x() - centro[0] + meia) * px / lado), int((centro[1] + meia - u.y()) * px / lado),
                           int((v.x() - centro[0] + meia) * px / lado), int((centro[1] + meia - v.y()) * px / lado))
        P.setFont(QFont("Arial", 8))
        for k in range(100, px, 100):
            _texto(P, k - 14, 0, 30, 13, str(k), fundo=130)
            _texto(P, 0, k - 6, 30, 13, str(k), fundo=130)
        P.end()
        nome = "vista_" + (janela or f"{centro[0]:.0f}_{centro[1]:.0f}_{lado:.0f}")
        png = self._arq(nome + ".png")
        tot.save(png)
        self.est.setdefault("vista", {})[nome] = [centro[0], centro[1], lado, px]
        self._guardar()
        return dict(png=png, vista=nome, metros_por_pixel=round(lado / px, 3), vias={f: self.vias[f]["at"].get("nome") for f in dentro})

    def _coord(self, p, vista):
        if not vista:
            return (float(p[0]), float(p[1]))
        x, y, lado, px = self.est["vista"][vista]
        return (x - lado / 2 + p[0] * lado / px, y + lado / 2 - p[1] * lado / px)

    def varrer(self, pagina=1, lado=None, colunas=3, linhas=2, px=640):
        """Folha com as janelas ainda por ver, para procurar ferrovia que falta no banco e a fonte não tem.

        Olhe cada quadro atrás de faixa estreita e regular com lastro, curva aberta, corte ou aterro, pátio, ponte estreita. Na
        dúvida, amplie com ver(centro=..., lado=150). Depois registre com marcar_vista(). Os quadros têm a rede em traço fino.
        """
        q = self.janelas(lado)
        j, lado = q["centros"], q["lado_m"]
        por = [n for n in j if n not in self.est["vistas"]]
        k = colunas * linhas
        lote = por[(pagina - 1) * k: pagina * k]
        if not lote:
            return dict(janelas=[], paginas=math.ceil(len(por) / k))
        tot = QImage(px * colunas, px * math.ceil(len(lote) / colunas), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setFont(QFont("Arial", 12, QFont.Weight.Bold))
        im = self._camada(self.est["imagem"])
        moldura = [(q.x(), q.y()) for q in self._area().asPolygon()[0]]
        for i, n in enumerate(lote):
            ox, oy, (cx, cy) = (i % colunas) * px, (i // colunas) * px, j[n]
            P.setClipRect(QRectF(ox, oy, px - 2, px - 2))
            P.drawImage(ox, oy, self._render(cx, cy, lado, px, [im]))

            def tela(q):
                return QPointF(ox + (q[0] - cx + lado / 2) * px / lado, oy + (cy + lado / 2 - q[1]) * px / lado)
            P.setPen(QPen(QColor("#ffe600"), 1))
            for f in self.vias.values():
                P.drawPolyline(QPolygonF([tela(z) for z in f["pts"]]))
            P.setPen(QPen(QColor("#00e5ff"), 1, Qt.PenStyle.DotLine))
            P.drawPolyline(QPolygonF([tela(z) for z in moldura]))
            P.fillRect(QRectF(ox, oy, 46, 22), QColor(0, 0, 0))
            P.setPen(QColor("#ffe600"))
            P.drawText(QRectF(ox, oy, 46, 22), int(Qt.AlignmentFlag.AlignCenter), n)
        P.end()
        png = self._arq(f"varredura_{pagina}.png")
        tot.save(png)
        return dict(png=png, janelas=lote, centros={n: j[n] for n in lote}, lado_m=lado, paginas=math.ceil(len(por) / k))

    def marcar_vista(self, janelas, observacao=""):
        """Registra as janelas que você olhou de verdade."""
        for j in [janelas] if isinstance(janelas, str) else janelas:
            self.est["vistas"][j] = observacao or "conferida"
        self._guardar()
        return dict(janelas_por_ver=self.janelas()["proximas"])

    def ver_atributos(self, pagina=1, ids=None, lado=60.0, colunas=5, linhas=4, px=300):
        """Painel com um trecho por quadro, sem vetor, e os valores do banco escritos em cima, para comparar com a imagem.

        t tipo, nl número de linhas, bit bitola, sit situação física, el eletrificada, ev ponte, viaduto ou túnel.
        """
        l = sorted(ids or self._na_area(), key=lambda f: (str(self.vias[f]["at"].get("nome")), f))
        k = colunas * linhas
        lote = l[(pagina - 1) * k: pagina * k]
        im = self._camada(self.est["imagem"])
        tot = QImage(px * colunas, px * max(1, math.ceil(len(lote) / colunas)), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
        for i, f in enumerate(lote):
            ox, oy, p, a = (i % colunas) * px, (i // colunas) * px, self.vias[f]["pts"], self.vias[f]["at"]
            L = C.comprimento(p)
            c = next((q for q in (C.ponto_em(p, L * s)[0] for s in (.38, .5, .62, .25, .75, .1, .9)) if self._dentro(q)), C.meio(p))
            P.drawImage(ox, oy, self._render(c[0], c[1], lado, px, [im]))
            _texto(P, ox, oy, px, 16, f"{f} {a.get('nome') or 'sem nome'}", "#ffe600", 255)
            _texto(P, ox, oy + 16, px, 16, f"t{a.get('tipo')} nl{a.get('nr_linhas')} bit{a.get('bitola')} sit{a.get('situacao_fisica')} el{a.get('eletrificada')}"
                   + (f" ev{a['tipo_elemento_viario']}" if a.get("tipo_elemento_viario") not in (97, None) else ""), "white", 255)
            P.setPen(QPen(QColor("black"), 2))
            P.drawRect(QRectF(ox, oy, px, px))
        P.end()
        png = self._arq(f"atributos_{pagina}.png")
        tot.save(png)
        return dict(png=png, vias=lote, paginas=math.ceil(len(l) / k), metros_por_pixel=round(lado / px, 3))

    def atributos_vistos(self, vias):
        """Registra os trechos cujos atributos você comparou com a imagem."""
        self.est["atributos_vistos"] = sorted(set(self.est["atributos_vistos"]) | set(vias))
        self._guardar()
        return dict(por_ver=len(set(self._na_area()) - set(self.est["atributos_vistos"])))

    def faixas_vistas(self, ids):
        """Registra os trechos que você olhou de ponta a ponta em ver_faixa(): linha sobre os trilhos, e viaduto ou túnel que o banco não tem."""
        self.est["faixas_vistas"] = sorted(set(self.est["faixas_vistas"]) | set([ids] if isinstance(ids, int) else ids))
        self._guardar()
        return dict(por_ver=sorted(set(self._na_area()) - set(self.est["faixas_vistas"])))

    # ================================================== viadutos e túneis
    def _obras_na_area(self):
        return [f for f in self._na_area() if self.vias[f]["at"].get("tipo_elemento_viario") in O.OBRAS]

    def ver_obras(self, ids=None, pagina=1, linhas=5, realce=True):
        """As duas pontas de cada viaduto, túnel e ponte, esticadas ao longo da linha: início à esquerda, fim à direita.

        A linha magenta é a ponta do banco; os números são metros a partir dela, negativos fora da obra. Olhe se ela cai onde o
        tabuleiro encosta no aterro ou no emboque, se o tipo, o nome e o material combinam com a imagem. Ponta fora do lugar:
        medir_obra(id, inicio=, fim=). Outro erro: apontar_atributo(). Depois: obras_vistas(ids).
        """
        l = [ids] if isinstance(ids, int) else ids or self._obras_na_area()
        lote = l[(pagina - 1) * linhas: pagina * linhas]
        if not lote:
            return dict(erro="Nenhum viaduto, túnel nem ponte nesta página.", paginas=math.ceil(len(l) / linhas))
        im, cr, dados = self._camada(self.est["imagem"]), self.cruzamentos(), {}
        for f in lote:
            a = self.vias[f]["at"]
            dados[f] = dict(tipo=a.get("tipo_elemento_viario"), obra=O.nome_tipo(a.get("tipo_elemento_viario")), nome=a.get("nome_elemento_viario"), m=round(C.comprimento(self.vias[f]["pts"])),
                            material=a.get("material_construcao_elemento_viario"), cruza=sorted({f'{x["classe"]} {x["nome"] or "sem nome"}' for x in cr if x["id"] == f}))
        png = O.folha((lambda *q: O.realca(self._render(*q, [im]))) if realce else (lambda *q: self._render(*q, [im])), C.ponto_em,
                      [(f, f'{f}  {x["obra"]} ({x["tipo"]})  {x["nome"] or "sem nome"}  mat {x["material"]}  {x["m"]} m', self.vias[f]["pts"], [v["pts"] for k, v in self.vias.items() if k != f])
                       for f, x in dados.items()], self._arq(f"obras_{pagina}.png"))
        return dict(png=png, paginas=math.ceil(len(l) / linhas), obras=dados)

    def medir_obra(self, id, inicio=None, fim=None):
        """Flag de ponta fora do lugar, com o número lido em ver_obras(): negativo, a obra devia ser maior; positivo, menor."""
        if id not in self._obras_na_area():
            return dict(erro=f"{id} não é viaduto, túnel nem ponte na área.")
        p, nome, n = self.vias[id]["pts"], O.nome_tipo(self.vias[id]["at"]["tipo_elemento_viario"]), 0
        for qual, d, q in (("inicial", inicio, p[0]), ("final", fim, p[-1])):
            if d is not None and abs(d) >= self.par["obra_ponta_m"]["valor"]:
                n += 1
                self.apontar(f"{nome.capitalize()} com a ponta {qual} fora do lugar: na imagem {'acaba' if qual == 'final' else 'começa'} cerca de {abs(d):.0f} m {'antes' if (d > 0) == (qual == 'final') else 'depois'}, no sentido do desenho",
                             ponto=q, vias=[id], cod="I02")
        return dict(flags=n, limite_m=self.par["obra_ponta_m"]["valor"])

    def obras_vistas(self, ids):
        """Registra os viadutos, túneis e pontes que você olhou de verdade nas duas pontas."""
        self.est["obras_vistas"] = sorted(set(self.est.get("obras_vistas", [])) | set([ids] if isinstance(ids, int) else ids))
        self._guardar()
        return dict(por_ver=len(set(self._obras_na_area()) - set(self.est["obras_vistas"])))

    # ============================================================ gravação
    def _montar(self):
        """Apontamentos aceitos -> flags. Os de atributo da mesma via viram um ponto só."""
        out, por = [], collections.OrderedDict()
        faltam = [x["geom"] for x in self.est["ap"] if x["cod"] in ("F01", "V01") and x["sit"] == "flag" and x["tipo"] != "p" and not x["vias"]]
        soltas = [x["geom"] for x in self.est["ap"] if x["cod"] == "R05" and x["sit"] == "flag"]
        ja = {self._chave(x) for x in self.est["ap"] if x["sit"] == "flag"}
        for x in self.est["ap"]:
            if x["sit"] == "descartado" or x["sit"] == "triar" and self._chave(x) in ja:
                continue
            if x["cod"] == "F02" and any(y["cod"] == "R09" and y["vias"] == x["vias"] for y in self.est["ap"]):
                continue
            if x["cod"] == "R06" and (any(C.projeta(x["geom"], g)[0] < 25 for g in faltam) or any(math.dist(x["geom"], q) < 25 for q in soltas)):
                continue  # o nó está certo: é a via que falta ou que se soltou ali que o explica
            duvida = x["sit"] == "triar"
            if x.get("campo") and len(x["vias"]) == 1 and x["tipo"] == "p":
                por.setdefault((x["vias"][0], duvida), []).append(x)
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

    def gravar_flags(self, mesmo_com_pendencias=False, salvar=False):
        """Escreve as flags em aux_revisao_p, _l e _a, em edição, para o operador conferir e salvar.

        Regravar troca só as flags deste agente que o corretor ainda não tocou. Não mexe em flag de outra pessoa.
        """
        s = self.situacao()
        pend = {k: s[k] for k in ("a_triar", "janelas_por_ver", "atributos_por_ver", "obras_por_ver", "faixas_por_ver") if s[k]}
        if pend and not mesmo_com_pendencias:
            return dict(erro="A revisão não terminou; conclua ou chame com mesmo_com_pendencias=True e explique ao operador.", pendencias=pend)
        if len(self.est["revisao"]) < 3:
            return dict(erro="Faltam camadas aux_revisao_p, _l ou _a.")
        antes = self._resumo()
        feitas, novas, tirou, tratadas = collections.Counter(), collections.defaultdict(list), 0, set()
        cams = {t: self._camada(i) for t, i in self.est["revisao"].items()}
        for t, c in cams.items():
            if not c.isEditable() and not c.startEditing():
                return dict(erro=f"A camada {c.name()} não aceita edição.")
        for t, c in cams.items():
            sai = []
            for f in c.getFeatures():
                m = re.match(rf"{MARCA} \[(.*?)\]", str(_limpo(f["observacao"]) or ""))
                if m and m.group(1).split(" ")[0] == os.path.basename(self.pasta).replace(" ", "_")[:40]:
                    if _limpo(f["corrigido"]) in (1, True) or _limpo(f["justificativa"]):
                        tratadas.add((t, str(f["descricao"])))
                    else:
                        sai.append(f.id())
            c.beginEditCommand("Agente revisor de ferrovia")
            c.deleteFeatures(sai)
            tirou += len(sai)
        for t, geom, l, duvida in self._montar():
            c = cams[t]
            vias = sorted({v for x in l for v in x["vias"]})
            desc = ("Confirmar: " if duvida else "") + "; ".join(x["desc"] for x in l)
            desc = desc if len(desc) <= 255 else desc[:252] + "..."
            if (t, desc) in tratadas:
                continue
            if t == "p":
                g = QgsGeometry.fromPointXY(QgsPointXY(*geom))
            elif t == "l":
                g = QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in geom])
            else:
                g = QgsGeometry.fromPolygonXY([[QgsPointXY(*q) for q in geom]])
            g.transform(self._tr(self.est["crs"], c.crs()))
            if QgsWkbTypes.isMultiType(c.wkbType()):
                g.convertToMultiType()
            f = QgsFeature(c.fields())
            f.setGeometry(g)
            u = str(uuid.uuid4())
            vals = dict(id=u, geocodigo=u, descricao=desc, subfase_id=self.est["subfase"], corrigido=2,
                        observacao=(f"{MARCA} [{os.path.basename(self.pasta).replace(' ', '_')[:40]}] {'+'.join(sorted({x['cod'] for x in l}))}"
                                    + (f" trecho {', '.join(map(str, vias[:12]))}" if vias else ""))[:255])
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
        intacta = self._resumo() == antes
        self._guardar("gravar_flags", flags=dict(feitas), salvo=salvar, pendencias=pend, vias_intactas=intacta)
        return dict(flags=dict(feitas), total=sum(feitas.values()), substituidas=tirou, salvo=salvar, pendencias=pend, camada_de_ferrovias_intacta=intacta,
                    mudou_desde_o_inicio=antes != self.est["resumo_vias"], relatorio=self.relatorio())

    def _fontes_usadas(self):
        """Seção do relatório: imagem, fontes na ordem de prioridade e consultas ao OpenStreetMap."""
        i, p = QgsProject.instance().mapLayer(self.est["imagem"] or ""), QgsProject.instance()
        d = p.mapLayer(self.est["dnit"] or "")
        t = ["## Imagem e fontes", ""] + (["**TESTE: a imagem vem da internet (Google ou semelhante). Esta revisão não serve para produção.**", ""] if self.est["teste"] else [])
        t += [f"- Imagem: {i.name()}, {F.tipo_imagem(i)}." if i else "- Imagem: não está mais no projeto.",
              f"- Dados oficiais: {'DNIT, ' + d.name() if d else 'nenhum carregado'}.",
              f"- Cartas antigas: {', '.join(x['nome'] for x in self.est['cartas']) or 'nenhuma'}.",
              f"- Vias e águas em volta: {', '.join(x['nome'] for x in self.est['entorno']) or 'nenhuma camada'}."]
        if self.est["consultas"]:
            t += ["- OpenStreetMap, só consulta (© contribuidores do OpenStreetMap, ODbL). Dúvidas: " + "; ".join(self.est["consultas"]) + ". Diferença para ele não é erro: cada uma foi decidida na imagem."]
        else:
            t += ["- OpenStreetMap: não consultado. Por isso não se verificou se alguma linha do banco foi copiada dele."]
        return t

    def relatorio(self):
        """relatorio_revisao.md na pasta de trabalho."""
        s, ap = self.situacao(), self.est["ap"]
        t = ["# Relatório da revisão de ferrovia", "",
             f'Modelo: {s["modelo"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}.',
             f'Trechos de ferrovia revisados: {s["vias"]}, {s["km"]:.2f} km'.replace(".", ",") + f'. Janelas olhadas: {s["janelas"] - s["janelas_por_ver"]} de {s["janelas"]}. '
             f'Trechos com atributos comparados à imagem: {s["vias"] - s["atributos_por_ver"]} de {s["vias"]}.',
             "A camada de ferrovias não foi alterada pelo revisor.", "", *self._fontes_usadas(), "", "## Flags", "", "| Nº | Camada | Código | Trecho | O que está errado | Como foi achado |", "|---|---|---|---|---|---|"]
        como = lambda x: "visto na imagem" if x["origem"] == "olho" else "regra" if x["grav"] == "erro" else "indicado por regra, conferido na imagem" if x["sit"] == "flag" else "regra, sem conferência"
        for x in ap:
            if x["sit"] != "descartado":
                d = x["desc"].replace("|", "/")
                t.append(f'| {x["n"]} | aux_revisao_{x["tipo"]} | {x["cod"]} | {", ".join(map(str, x["vias"][:8]))} | {"Confirmar: " if x["sit"] == "triar" else ""}{d} | {como(x)} |')
        fora = [x for x in ap if x["sit"] == "descartado"]
        t += ["", "Erros de atributo do mesmo trecho ficam juntos num ponto só na camada.", "", "## Indicações descartadas", ""]
        t += [f'- {x["cod"]}, trecho {", ".join(map(str, x["vias"][:4])) or "-"}: {x["desc"]}. Motivo: {x["motivo"]}' for x in fora] or ["Nenhuma."]
        t += ["", "## Observações das janelas", ""] + ([f"- {k}: {v}" for k, v in self.est["vistas"].items() if v != "conferida"] or ["Nenhuma."])
        if self.est.get("brigas"):
            t += ["", "## Fontes que se contradizem", "", "O banco segue a fonte que vale mais (DNIT, depois carta antiga, depois OpenStreetMap); não há flag.", "",
                  "| Trecho | Campo | Banco | DNIT | Carta antiga | OpenStreetMap |", "|---|---|---|---|---|---|"]
            t += [f'| {b["via"]} | {b["campo"]} | {b["banco"]} | {b.get("DNIT", "-")} | {b.get("carta antiga", "-")} | {b.get("OpenStreetMap", "-")} |' for b in self.est["brigas"]]
        with open(self._arq("relatorio_revisao.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return self._arq("relatorio_revisao.md")
