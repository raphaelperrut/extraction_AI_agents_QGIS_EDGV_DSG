# -*- coding: utf-8 -*-
"""Revisor de planimetria: confere geometria, mínimos, regras espaciais, atributos, fontes e imagem, e só escreve flags em aux_revisao_p, _l e _a.

As camadas de planimetria, vias, hidrografia, área edificada e edificação são abertas apenas para leitura. Nada aqui chama startEditing() nelas.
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

from .base import GEO, caixa_texto, leia, limpo
from .checagens import Checagens
from .comum import Comum, NAO_OFICIAL, NOME_FORMA, NOME_ORIGEM, dec, meio, r1
from .geometria import comprimento, linha, poligono, ponto_em
from .duvidas import Duvidas

MARCA = "plan_rev"


class Revisor(Duvidas, Checagens, Comum):
    """Uma revisão: uma área, uma imagem, um banco. O estado fica na pasta.

    Código da feição: letra da classe, p, l ou a (ponto, linha, polígono) e o fid. Ep12 é a feição 12 de infra_elemento_energia_p; Oa3, a 3 de constr_ocupacao_solo_a.
    """
    ESTADO = "revisao.json"

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = leia("parametros.json"), leia("modelo_planimetria.json")
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, camadas={}, camadas_limite=None, fonte=None, mde=None, sem_prerequisitos=None, revisao={}, modelo="2.0", sombra=None, fontes=[], fontes_lidas=[], teste=False, origens={}, consultas={}, sem_fontes=None, subfase=None, impressao=None, ap=[], prox=1,
                        vistas={}, registro=[], feitas=[], olhadas=[])
        self.f, self.sem_geometria, self._novos = {}, {}, []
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

    def _cod(self, cam, fid):
        return f"{self._letra(cam[:-2])}{cam[-1]}{fid}"

    # ============================================================ preparo
    def definir(self, banco="infra_elemento_energia_p", imagem=None, area=None, linhas=None, sem_prerequisitos=None, subfase_id=None, sem_fontes=None, teste=False):
        """Diz o que revisar.

        banco: qualquer camada de planimetria do banco; as outras e as de revisão, do mesmo banco, entram sozinhas.
        area: camada de moldura (usa a seleção, se houver), [xmin, ymin, xmax, ymax] em graus, ou "tela".
        imagem: camada aberta no projeto: ortoimagem local ou serviço WMS. Google Satellite é recusado; teste=True o aceita, só para teste que o operador pediu, e o relatório sai marcado.
        sem_fontes: motivo, dito pelo operador, para revisar sem nenhum dado oficial nem carta antiga aberta no projeto.
        linhas: camadas com outro nome: {"R": vias, "F": ferrovia, "H": drenagem, "agua": massa d'água, "area_edificada": ..., "edificacao": ...}, cada uma uma lista.
        sem_prerequisitos: motivo, dito pelo operador, para revisar sem as camadas anteriores do fluxo.
        """
        if imagem:
            e = self._usa_imagem(imagem, teste)
            if e:
                return dict(erro=e)
        if sem_fontes:
            self.est["sem_fontes"] = sem_fontes
            self._feito("fontes")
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
        modelo = "2.0" if "geocodigo" in ref.fields().names() else "1.4"
        cams = {n: l[0].id() for n in self.modelos[modelo]["camadas"] if (l := acha(n))}
        if not cams:
            return dict(erro="Essa camada não é de um banco com camadas de planimetria da EDGV Topo.")
        if self.est["fonte"] not in (None, fonte(ref)):  # outro banco: outra revisão
            self.est.update(ap=[], prox=1, vistas={}, feitas=["fontes"] if sem_fontes else [], olhadas=[])
        self.est.update(camadas=cams, fonte=fonte(ref), modelo=modelo, revisao={})
        if sem_prerequisitos:
            self.est["sem_prerequisitos"] = sem_prerequisitos
        if subfase_id is not None:
            self.est["subfase"] = int(subfase_id)
        if linhas is not None:
            self.est["camadas_limite"] = linhas
        if area is not None and not self._le_area(area):
            return dict(erro="Área vazia.")
        if not self.est["area"]:
            return dict(erro="Informe a area.")
        for s in "pla":
            l = acha(f"aux_revisao_{s}") or p.mapLayersByName(f"aux_revisao_{s}")
            if l:
                self.est["revisao"][s] = l[0].id()
        self._ae = self._agua = self._vias = self._edif = None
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
        self.f, self.sem_geometria = {}, {}
        for n, i in self.est["camadas"].items():
            for x in self._le(n, self._camada(i)):
                k = self._cod(n, x["fid"])
                if x["g"] is None:
                    self.sem_geometria[k] = f"{n} {x['fid']}"
                else:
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
        p = self.prerequisitos()
        por = collections.Counter(self._regra(x["classe"], x["at"].get("tipo"))["grupo"] if self._regra(x["classe"], x["at"].get("tipo")) else "tipo fora do catálogo" for x in self.f.values())
        s = dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, feicoes=len(self.f), por_grupo=dict(por), por_forma={NOME_FORMA[k]: n for k, n in collections.Counter(x["forma"] for x in self.f.values()).items()},
                 area_km2=p["area_km2"], edificada_km2=p["edificada_km2"], fontes_lidas=self.est["fontes_lidas"], camadas_revisao=sorted(self.est["revisao"]), flags=sum(x["sit"] == "flag" for x in ap), a_triar=len(self._abertos()),
                 descartados=sum(x["sit"] == "descartado" for x in ap), janelas=j["total"], janelas_por_ver=j["por_ver"], feicoes_por_ver=sum(k not in self.est["olhadas"] for k in self.f), checagens_feitas=self.est["feitas"])
        if p["faltam"] and not self.est["sem_prerequisitos"]:
            s["aviso_camadas"] = f"Não abertas: {', '.join(p['faltam'])}. Se existem no banco e têm feições nesta área, abra-as: sem elas ficam de fora as checagens de via por cima, água, ferrovia e edificação."
        if self._imagem_google():
            s["erro_imagem" if self._imagem_proibida() else "teste"] = "A imagem é do Google, que não se usa em produção." + ("" if self._imagem_proibida() else " Esta revisão é só teste.")
        if len(self.est["revisao"]) < 3:
            s["aviso"] = "Faltam camadas aux_revisao no projeto e no banco; veja criar_camadas_revisao(caminho)."
        if self.est["camadas"] and not self.f:
            s["sem_feicoes"] = "As camadas do banco não estão abertas neste projeto (ou a área está vazia): chame definir() de novo; as decisões tomadas continuam."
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
            return (x["cod"], tuple(sorted(x["fs"])), x.get("campo"), round(c[0] / 3), round(c[1] / 3))
        novos = [x for x in self._novos if x["tipo"] != "p" or self._dentro(x["geom"]) or self._borda(x["geom"]) <= 30]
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
        """Tudo o que não depende de imagem nem de rede: geometria, mínimos, regras espaciais oficiais, repetição e atributos."""
        self._carrega()
        self._novos = []
        self._ch_geometria()
        self._ch_regras()
        self._ch_atributos()
        self._ch_duvidas()
        r = self._entra(self._codigos("G", "M", "L", "T", "A", "E", "H", "F", "C") | {"V02", "Q01"})
        self._feito("regras")
        self._guardar("verificar", **{k: r[k] for k in ("erros", "a_confirmar")})
        return dict(feicoes=len(self.f), **r)

    def conferir_fontes(self, camada, classe=None, tipo=None, rotulo=None, campo_tipo=None, campo_nome=None, mapa=None, origem=None):
        """Compara com uma camada aberta no projeto. Chame uma vez por fonte, em qualquer ordem. Tudo vai para a triagem.

        origem: 'oficial' (ANEEL, ANM, ANAC, ANP, IPHAN, IBGE, DNIT, ANA...), 'carta' (carta antiga do Exército) ou 'nao_oficial'. Onde duas fontes falam da mesma feição, só vale a de maior prioridade.
        Dado não oficial só levanta a dúvida de que falta algo; nunca diz que um atributo ou uma posição está errado. Para o OpenStreetMap, use consultar_osm() no lugar da dúvida.
        Diga classe e tipo, ou campo_tipo com mapa={"valor": codigo}, como no executor.
        """
        if not (c := self._classe(classe)):
            return dict(erro="Diga a classe das feições dessa camada.", classes={v: k for k, v in self.par["letras"].items()})
        cam = self._camada(camada)
        rot = rotulo or cam.name()
        if re.search(NAO_OFICIAL, f"{cam.name()} {cam.source()}", re.I) and origem != "nao_oficial":
            return dict(erro="Esta camada parece ser do OpenStreetMap ou de outro dado não oficial: use origem='nao_oficial'.")
        e = self._registra_origem(rot, origem)
        if e:
            return dict(erro=e)
        novos = self._da_camada(cam, rot, c, tipo, campo_tipo, campo_nome, mapa)
        self.est["fontes"] = [x for x in self.est["fontes"] if x["fonte"] != rot] + novos
        if rot not in self.est["fontes_lidas"]:
            self.est["fontes_lidas"].append(rot)
        self._novos = []
        self._ch_fontes()
        r = self._entra(self._codigos("S"))
        self._feito("fontes")
        self._guardar("conferir_fontes", fonte=rot, feicoes=len(novos), **{k: r[k] for k in ("erros", "a_confirmar")})
        return dict(feicoes_da_fonte=len(novos), **r)

    def conferir_copia(self):
        """Procura no banco geometria copiada do OpenStreetMap, vértice por vértice, que a licença dele não deixa ficar na base. Lê o OpenStreetMap da área só para comparar; não guarda nada dele."""
        try:
            l = self._osm(self._area().boundingBox())
        except RuntimeError as e:
            return dict(erro=f"O OpenStreetMap não respondeu: {e}")
        self._novos = []
        por = collections.defaultdict(list)
        for x in l:
            por[x["classe"]].append((x["forma"], x["pts"]))
        for k, x in self.f.items():
            if self._copia(x["forma"], x["pts"], por[x["classe"]]):
                self._ap("K01", "conferir", k, f"{self._nt(k)}: geometria igual à do OpenStreetMap. Redesenhar pela imagem, por causa da licença")
        r = self._entra({"K01"})
        self._feito("cópia")
        self._guardar("conferir_copia", iguais=r["a_confirmar"])
        return dict(iguais=r["a_confirmar"], feicoes=len(self.f))

    def medir(self):
        """Compara com a imagem: campo, painel solar e solo escavado que parecem faltar, e os do banco que não aparecem ou estão fora do lugar. Tudo vai para a triagem.

        Torre, cemitério, pista e o resto a máquina não reconhece: são as janelas e as folhas de ver_feicoes() que respondem por eles.
        """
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

    def _itens(self):
        return [(k, self._letra(x["classe"]), x["forma"], x["pts"]) for k, x in self.f.items()]

    def triagem(self, pagina=1, ns=None, colunas=3, linhas=5, px=230):
        """Painel com os apontamentos a confirmar: à esquerda a imagem limpa, à direita com a planimetria e o alvo em amarelo. Olhe e chame confirmar() ou descartar()."""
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
            c, lado = self._centro(x), 90.0
            if x["tipo"] != "p":
                xs, ys = [q[0] for q in x["geom"]], [q[1] for q in x["geom"]]
                c, lado = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), min(1000.0, max(90.0, 2 * max(max(xs) - min(xs), max(ys) - min(ys))))
            q = self._render(c[0], c[1], lado, px, [im])
            P.drawImage(ox, oy, q)
            P.drawImage(ox + px, oy, q)
            self._desenha(P, self._fundo(), c, lado, px, ox + px, oy, ids=False, grosso=1)
            self._pinta(P, self._itens(), c, lado, px, ox + px, oy, ids=False, grosso=1.5)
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
        """Flag do que você viu na imagem e nenhuma regra pegou. Use um de: ponto, linha ou area; se for sobre uma feição do banco, basta feicoes.

        Com vista, as coordenadas são pixels do arquivo de ver(); sem vista, são UTM.
        """
        dado = [(t, g) for t, g in (("p", ponto), ("l", linha), ("a", area)) if g is not None]
        if not dado and feicoes and feicoes[0] in self.f:
            x = self.f[feicoes[0]]
            dado, vista = [("p", x["pts"][0]) if x["forma"] == "p" else (x["forma"], x["pts"])], None
        if len(dado) != 1:
            return dict(erro="Informe só um: ponto, linha ou area; ou feicoes, com um código que exista no banco.")
        t, g = dado[0]
        g = [self._coord(g, vista)] if t == "p" else [self._coord(q, vista) for q in g]
        if t == "l" and len(g) < 2 or t == "a" and len(g) < 3:
            return dict(erro="Pontos de menos.")
        if t == "a" and g[0] != g[-1]:
            g.append(g[0])
        if not any(self._dentro(q) or self._borda(q) < 1 for q in g):
            return dict(erro="Fora da área de revisão.")
        onde = QgsGeometry.fromPointXY(QgsPointXY(*g[0])) if t == "p" else QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in g]) if t == "l" else poligono([g])
        longe = {k: round(self.f[k]["g"].distance(onde)) for k in feicoes if k in self.f and self.f[k]["g"].distance(onde) > 150}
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
        Cor por classe: verde ocupação do solo, laranja mineral, rosa energia, azul-claro infraestrutura, branco pista de pouso, salmão corte e aterro. Círculo branco: flag já feita.
        """
        if janela:
            j = self.janelas()
            if janela not in j["centros"]:
                return dict(erro=f"Janela {janela} não existe.")
            centro, lado = j["centros"][janela], j["lado_m"] * 1.06
        elif not centro:
            b = self._area().boundingBox()
            centro, lado = (b.center().x(), b.center().y()), lado or max(b.width(), b.height()) * 1.04
        lado = lado or 300.0
        q = self._render(centro[0], centro[1], lado, px, [self._camada(self.est["imagem"])])
        nome = f"vista_{janela or f'{centro[0]:.0f}_{centro[1]:.0f}_{lado:.0f}'}"
        vis = []
        if vetor:
            P = QPainter(q)
            P.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._desenha(P, self._fundo(), centro, lado, px, ids=False)
            vis = self._pinta(P, self._itens(), centro, lado, px, ids=ids and lado < 1500)
            P.setPen(QPen(QColor("white"), 1.5))
            for x in self.est["ap"]:
                c = self._centro(x)
                if x["sit"] == "flag" and abs(c[0] - centro[0]) < lado / 2 and abs(c[1] - centro[1]) < lado / 2:
                    P.drawEllipse(QPointF((c[0] - centro[0] + lado / 2) * px / lado, (centro[1] + lado / 2 - c[1]) * px / lado), 16, 16)
            P.end()
        arq, _ = self._tela(q, [], centro, lado, px, nome, False)
        return dict(arquivo=arq, vista=nome, metros_por_pixel=round(lado / px, 3), feicoes=vis if lado < 1500 else len(vis))

    def janelas(self, lado=None):
        """Quadros de 24 mm na carta (600 m em 1:25.000) que cobrem a área. Olhe todos."""
        return super().janelas(lado or self.est.get("lado") or 0.024 * self.escala)

    def ver_feicoes(self, pagina=1, ids=None, colunas=5, linhas=4, px=270):
        """Folha com as feições do banco, uma por quadro, para olhar tipo, posição e contorno. Todas têm de ser olhadas antes de gravar. Ponto leva só uma marca ao lado, para o alvo ficar à vista."""
        l = [k for k in ([ids] if isinstance(ids, str) else ids)] if ids else sorted(self.f, key=lambda k: (self.f[k]["at"].get("tipo") == 1401, k[:2], self.f[k]["fid"]))
        ruim = [k for k in l if k not in self.f]
        n = colunas * linhas
        parte = l[(pagina - 1) * n:pagina * n]
        if ruim or not parte:
            return dict(erro="Não existe.", ids=ruim) if ruim else dict(arquivo=None, paginas=math.ceil(len(l) / n))
        im = QImage(colunas * px, math.ceil(len(parte) / colunas) * (px + 18), QImage.Format.Format_RGB32)
        im.fill(QColor("black"))
        P, base, todos = QPainter(im), self._camada(self.est["imagem"]), self._itens()
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, k in enumerate(parte):
            x, ox, oy = self.f[k], (i % colunas) * px, (i // colunas) * (px + 18) + 18
            xs, ys = [p[0] for p in x["pts"]], [p[1] for p in x["pts"]]
            c, lado = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), max(70.0, 1.6 * max(max(xs) - min(xs), max(ys) - min(ys)))
            P.drawImage(QRectF(ox, oy, px, px), self._render(c[0], c[1], lado, px, [base]))
            self._pinta(P, [z for z in todos if z[0] != k], c, lado, px, ox, oy, ids=False, grosso=1)
            if x["forma"] == "p":
                P.setPen(QPen(QColor("#ffff00"), 1.5))
                P.drawLine(QPointF(ox + px / 2 - 22, oy + px / 2), QPointF(ox + px / 2 - 7, oy + px / 2))
                P.drawLine(QPointF(ox + px / 2 + 7, oy + px / 2), QPointF(ox + px / 2 + 22, oy + px / 2))
            else:
                self._pinta(P, [z for z in todos if z[0] == k], c, lado, px, ox, oy, ids=False, grosso=2.2)
            P.setFont(QFont("Arial", 8, QFont.Weight.Bold))
            caixa_texto(P, ox, oy - 18, px, 18, f"{k} {self._nome_tipo(x['classe'], x['at'].get('tipo'))[:26]} {lado:.0f} m", "#ffe600", 255)
            P.setPen(QPen(QColor("black"), 3))
            P.drawRect(ox, oy, px, px)
        P.end()
        arq = self._arq(f"feicoes_{pagina}.jpg")
        im.save(arq, "JPG", 88)
        self.est["olhadas"] = sorted(set(self.est["olhadas"]) | set(parte))
        self._grava_estado()
        return dict(arquivo=arq, paginas=math.ceil(len(l) / n), itens=[dict(feicao=k, nome=self.f[k]["at"].get("nome"), centro=r1(meio(self.f[k]["forma"], self.f[k]["pts"]))) for k in parte])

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
            l.sort(key=lambda x: (x["cod"] == "A03", x["cod"]))  # o "incomum" por último: a fonte explica melhor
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
        if self._imagem_proibida():
            return dict(erro="A imagem é do Google, que não se usa em produção: refaça a conferência com a ortoimagem local ou o WMS.")
        s = self.situacao()
        pend = {k: s[k] for k in ("a_triar", "janelas_por_ver", "feicoes_por_ver") if s[k]}
        falta = [x for x in ("regras", "fontes", "imagem") if x not in self.est["feitas"]]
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
            c.beginEditCommand("Agente revisor de planimetria")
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
            onde = ", ".join(f'{self.f[v]["cam"]} {self.f[v]["fid"]}' if v in self.f else self.sem_geometria.get(v, v) for v in fs[:4])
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
        return dict(flags=dict(feitas), total=sum(feitas.values()), substituidas=tirou, salvo=salvar, pendencias=pend, planimetria_intacta=intacta,
                    mudou_desde_o_inicio=antes != self.est["impressao"], relatorio=self.relatorio())

    def relatorio(self):
        """relatorio_revisao.md na pasta de trabalho."""
        s, ap = self.situacao(), self.est["ap"]
        t = ["# Relatório da revisão de planimetria", "", f'Modelo: {s["modelo"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}. Área: {dec(self._area().area() / 1e6, 2)} km², dos quais {dec(s["edificada_km2"], 2)} km² de área edificada.',
             f'Feições: {s["feicoes"]} (' + ", ".join(f"{self.par['grupos'].get(k, k)}: {n}" for k, n in s["por_grupo"].items()) + f'). Fontes consultadas: {", ".join(f"{n} ({NOME_ORIGEM.get(self._origem(n), '-')})" for n in s["fontes_lidas"]) or "nenhuma (" + (self.est["sem_fontes"] or "sem motivo informado") + ")"}. Janelas olhadas: {s["janelas"] - s["janelas_por_ver"]} de {s["janelas"]}. Feições olhadas uma a uma: {s["feicoes"] - s["feicoes_por_ver"]}.',
             f'Imagem: {self._nome_imagem()}.',
             f'Checagens feitas: {", ".join(s["checagens_feitas"]) or "nenhuma"}.',
             "As camadas de planimetria não foram alteradas pelo revisor.", "", "## Flags", "", "| Nº | Camada | Código | Feição | O que está errado | Como foi achado |", "|---|---|---|---|---|---|"]

        def como(x):
            return "visto na imagem" if x["origem"] == "olho" else "regra" if x["grav"] == "erro" else "indicado por regra, conferido na imagem" if x["sit"] == "flag" else "regra, sem conferência"
        for x in ap:
            if x["sit"] != "descartado":
                d = x["desc"].replace("|", "/")
                t.append(f'| {x["n"]} | aux_revisao_{x["tipo"]} | {x["cod"]} | {", ".join(x["fs"][:8])} | {"Confirmar: " if x["sit"] == "triar" else ""}{d} | {como(x)} |')
        fora = [x for x in ap if x["sit"] == "descartado"]
        t += ["", "Código da feição: letra da classe (O ocupação do solo, X mineral, E energia, I infraestrutura, P pista de pouso, D duto, H hidrovia, N fisiográfico, A corte e aterro, C cerca e muro, U área de uso, V obstáculo vertical), p, l ou a, e o fid.",
              "Erros de atributo da mesma feição ficam juntos num ponto só na camada.", "", "## Indicações descartadas", ""]
        t += [f'- {x["cod"]}, {", ".join(x["fs"][:4]) or "-"}: {x["desc"]}. Motivo: {x["motivo"]}' for x in fora] or ["Nenhuma."]
        t += ["", "## Consultas ao OpenStreetMap", "", "Só para tirar dúvida; nenhuma flag sai de diferença com ele.", ""]
        t += [f'- {n}. Em {c["centro"]}, {c["lado"]:.0f} m: {c["duvida"]} Resposta: {", ".join(c["achou"]) or "nada ali"}.' for n, c in self.est["consultas"].items()] or ["Nenhuma."]
        t += ["", "## Observações das janelas", ""] + ([f"- {k}: {v}" for k, v in self.est["vistas"].items() if v != "conferida"] or ["Nenhuma."])
        with open(self._arq("relatorio_revisao.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return self._arq("relatorio_revisao.md")
