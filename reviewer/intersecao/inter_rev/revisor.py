# -*- coding: utf-8 -*-
"""Revisor da interseção de hidrografia com transporte: confere cruzamentos, obras, pontas, vértices, atributos, fontes e imagem, e só escreve flags em aux_revisao_p, _l e _a.

As camadas de via, ferrovia, hidrografia e elemento viário são abertas apenas para leitura. Nada aqui chama startEditing() nelas.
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
from .comum import BUEIRO, CLASSES, ELE, NIV, NOMES, VAUS, VIA, Comum, dec
from .geometria import comprimento, linha, poligono, ponto, ponto_em
from .duvidas import Duvidas

MARCA = "inter_rev"


class Revisor(Duvidas, Checagens, Comum):
    """Uma revisão: uma área, uma imagem, um banco. O estado fica na pasta.

    Código da feição: letra e fid. R via, F ferrovia, H drenagem, L infra_elemento_viario_l, N passagem em nível.
    """
    ESTADO = "revisao.json"

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = leia("parametros.json"), leia("modelo_intersecao.json")
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, camadas={}, revisao={}, modelo="2.0", fontes=[], fontes_lidas=[], classes={}, consultas_osm=[], imagem_teste=None, subfase=None, impressao=None, ap=[], prox=1, vistas={}, registro=[], feitas=[])
        self.f, self.sem_geometria, self._novos, self.O, self.C, self.N = {}, [], [], [], [], []
        if os.path.exists(self._arq(self.ESTADO)):
            with open(self._arq(self.ESTADO), encoding="utf-8") as f:
                self.est.update(json.load(f))
            self.escala = escala or self.est.get("escala", self.escala)
            if any("ordem" not in f for f in self.est["fontes"]):  # pasta da versão 0.1.0: as fontes não tinham prioridade e vinham do OpenStreetMap
                self.est.update(fontes=[], fontes_lidas=[], feitas=[x for x in self.est["feitas"] if x != "fontes"])
            if self.est["camadas"] and all(QgsProject.instance().mapLayer(i) for i in self.est["camadas"].values()):
                self._carrega()

    # ============================================================== estado
    def _guardar(self, acao=None, **dados):
        if acao:
            self._registra(acao, dados)
        self._grava_estado()

    def _geo(self, k):
        return self.f[k]["g"] if "g" in self.f[k] else ponto(self.f[k]["p"])

    # ============================================================ preparo
    def definir(self, imagem=None, area=None, camadas=None, subfase_id=None, teste=False):
        """Diz o que revisar.

        imagem: nome ou id de uma ortoimagem local ou de um WMS já aberto no projeto. teste=True: só quando o operador disser que é teste; aceita o Google Satellite, e o relatório registra. area: camada de moldura (usa a seleção, se houver), [xmin, ymin, xmax, ymax] em graus, ou "tela".
        camadas: só se o nome no projeto não for o da EDGV ou se houver duas com o mesmo nome. Exemplo: {"via": "minhas_vias", "ferrovia": ..., "drenagem": ..., "agua": ..., "elemento": ..., "nivel": ...}.
        """
        if imagem:
            e = self._define_imagem(imagem, teste)
            if e:
                return e
        for n, ref in (camadas or {}).items():
            if n not in self.par["camadas"]:
                return dict(erro=f"Classe desconhecida: {n}.", classes=list(self.par["camadas"]))
            self.est["camadas"][self.par["camadas"][n]] = self._camada(ref).id()
        for n in self.par["camadas"].values():
            c = self._id_camada(n)
            if c is not None:
                self.est["camadas"][n] = c.id()
        falta = [n for n in ("via", "drenagem") if self._id_camada(self.par["camadas"][n]) is None]
        if falta:
            return dict(erro=f"Falta abrir no projeto: {', '.join(falta)}.")
        c = self._id_camada(ELE) or self._id_camada(VIA)
        self.est["modelo"] = "2.0" if "geocodigo" in c.fields().names() else "1.4"
        if subfase_id is not None:
            self.est["subfase"] = int(subfase_id)
        if area is not None and not self._le_area(area):
            return dict(erro="Área vazia.")
        if not self.est["area"]:
            return dict(erro="Informe a area.")
        p, dono = QgsProject.instance(), (self._id_camada(ELE) or self._id_camada(VIA)).source().split("|")[0]
        self.est["revisao"] = {}
        for s in "pla":
            l = sorted(p.mapLayersByName(f"aux_revisao_{s}"), key=lambda c: c.source().split("|")[0] != dono)  # de preferência, a do mesmo banco da obra
            if l:
                self.est["revisao"][s] = l[0].id()
        self._carrega()
        self.est["impressao"] = self._impressao()
        self._guardar("definir", modelo=self.est["modelo"], obras=len(self.O), cruzamentos=len(self.C))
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
        """Lê as linhas da área, as obras e os cruzamentos."""
        self._ler()
        self.O, self.C, self.N = self._obras_do_banco(), self._acha_cruzamentos(), self._pontos_nivel()
        self.sem_geometria = [(n, i) for n in (ELE, NIV) for i in self._sem_geometria(n)]
        self.f = {v["k"]: v for d in (*self.L.values(), self.E) for v in d.values()} | {n["k"]: n for n in self.N}

    def _impressao(self):
        """Impressão digital das camadas inteiras (geometria e atributos), para provar que nada mudou."""
        h = hashlib.sha256()
        for n in sorted(self.par["camadas"].values()):
            c = self._id_camada(n)
            if c is None:
                continue
            h.update(n.encode())
            for f in sorted(c.getFeatures(), key=lambda f: f.id()):
                h.update(repr((f.id(), [None if limpo(x) is None else str(x) for x in f.attributes()])).encode("utf-8"))
                h.update(bytes(f.geometry().asWkb()))
        return h.hexdigest()

    @staticmethod
    def _lugar(x):
        return f'{x["t"]}{x["m"]} {x["p"][0]:.0f} {x["p"][1]:.0f}'

    def _por_ver(self):
        return [i for i, x in enumerate(self.C, 1) if self._lugar(x) not in self.est["vistas"]]

    def situacao(self):
        """Onde a revisão está e o que falta."""
        ap, p = self.est["ap"], self.prerequisitos()
        s = dict(imagem=self._texto_imagem(), modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, cruzamentos=dict(collections.Counter("via x ferrovia" if x["t"] == "N" else "com água" for x in self.C)),
                 obras=dict(collections.Counter(NOMES[o["tipo"]] for o in self.O)), fontes_lidas=self.est["fontes_lidas"], camadas_revisao=sorted(self.est["revisao"]), flags=sum(x["sit"] == "flag" for x in ap), a_triar=len(self._abertos()),
                 descartados=sum(x["sit"] == "descartado" for x in ap), cruzamentos_por_ver=len(self._por_ver()), checagens_feitas=self.est["feitas"])
        if p["faltam"]:
            s["aviso_camadas"] = f"Não abertas: {', '.join(p['faltam'])}. Se existem no banco e têm feições nesta área, abra-as: os cruzamentos delas ficam de fora."
        if len(self.est["revisao"]) < 3:
            s["aviso"] = "Faltam camadas aux_revisao no projeto; veja criar_camadas_revisao(caminho)."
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
        """Tudo o que não depende de imagem nem de rede: cruzamentos sem obra, obras fora do lugar, pontas, vértices e atributos."""
        self._carrega()
        self._novos = []
        self._ch_geometria()
        self._ch_cruzamentos()
        self._ch_atributos()
        self._ch_duvidas()
        r = self._entra(self._codigos("G", "C", "A") | {"Q01"})
        self._feito("regras")
        self._guardar("verificar", **{k: r[k] for k in ("erros", "a_confirmar")})
        return dict(obras=len(self.O), cruzamentos=len(self.C), **r)

    def conferir_fontes(self, camada, classe, rotulo=None, campo_tipo=None, campo_nome=None, campo_material=None, mapa=None):
        """Compara tipo, nome e material com uma camada aberta no projeto. classe: "oficial" (DNIT, IBGE, ANA...), "carta_antiga" (do Exército) ou "nao_oficial". Chame uma vez por fonte. Tudo vai para a triagem.

        Quando as fontes discordam, vale a mais prioritária. O lugar da obra não se confere com a fonte: quem manda é a imagem. Não lê o OpenStreetMap: para dúvida, consultar_osm().
        """
        rot, novos = self._le_fonte(camada, classe, rotulo, campo_tipo, campo_nome, campo_material, mapa)
        if rot is None:
            return novos
        self.est["fontes"] = [x for x in self.est["fontes"] if x["fonte"] != rot] + novos
        lido = f"{rot} ({CLASSES[classe][1] if classe == 'carta_antiga' else classe.replace('nao_', 'não ')})"
        self.est["fontes_lidas"] = [x for x in self.est["fontes_lidas"] if not x.startswith("nenhuma") and x != lido] + [lido]
        self._novos = []
        self._ch_fontes()
        r = self._entra(self._codigos("F"))
        self._feito("fontes")
        self._guardar("conferir_fontes", fonte=lido, obras=len(novos), **{k: r[k] for k in ("erros", "a_confirmar")})
        return dict(obras_na_fonte=len(novos), **r)

    def sem_fontes(self, motivo):
        """Registra que nenhuma fonte foi usada e por quê. Pergunte antes ao operador se ele tem DNIT, IBGE, ANA ou carta antiga. Os nomes das obras vão para a triagem, por falta de fonte."""
        r = super().sem_fontes(motivo)
        if "erro" in r:
            return r
        self._novos = []
        self._ch_fontes()
        self._feito("fontes")
        r.update(self._entra(self._codigos("F")))
        self._guardar()
        return r

    def consultar_osm(self, x, motivo):
        """Última saída para uma dúvida: o que o OpenStreetMap diz em volta de cruzamentos (["X7"]) ou de pontos [[x, y]]. Devolve palavras, sem posição. Diferença com ele não é erro: olhe a imagem."""
        x = [x] if isinstance(x, str) else x
        if any(isinstance(q, str) and not (q[1:].isdigit() and 0 < int(q[1:]) <= len(self.C)) for q in x):
            return dict(erro="Cruzamento inexistente.")
        return self._consulta_osm([(q, self.C[int(q[1:]) - 1]["p"]) if isinstance(q, str) else (f"[{q[0]:.0f}, {q[1]:.0f}]", q) for q in x], motivo)

    def medir(self):
        """Compara o tipo de cada obra com os indícios da imagem. Tudo vai para a triagem."""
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

    def _desenho_obras(self):
        return [("", "G" if o["tipo"] == BUEIRO else "P" if o["tipo"] in VAUS else "L", "p" if len(o["linha"]) == 1 else "l", o["linha"][0] if len(o["linha"]) == 1 else [o["linha"]]) for o in self.O]

    def triagem(self, pagina=1, ns=None, colunas=3, linhas=4, px=300):
        """Painel com os apontamentos a confirmar: à esquerda a imagem limpa, à direita com as linhas, as obras e o alvo em amarelo. Olhe e chame confirmar() ou descartar()."""
        l = [[x] for x in self.est["ap"] if x["n"] in ns] if ns else self._abertos()
        k = colunas * linhas
        lote = l[(pagina - 1) * k: pagina * k]
        if not lote:
            return dict(a_triar=0)
        tot = QImage(px * colunas * 2, px * math.ceil(len(lote) / colunas), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        im = self._imagem()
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
            self._desenha(P, self._desenho_obras(), c, lado, px, ox + px, oy, ids=False, grosso=3, seta=False)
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
    def ver_cruzamentos(self, ids=None, pagina=1, colunas=3, linhas=3, px=330, lado=90.0):
        """Folha de nove cruzamentos: à esquerda a imagem limpa, à direita com vias (amarelo), ferrovia (branco), drenagem e margens (azul) e obras (rosa ponte ou túnel, lilás vau, vermelho bueiro). Olhe o arquivo.

        Sem ids, mostra os que faltam ver. Depois de olhar, chame marcar_vistos(). O que estiver errado e nenhuma regra pegou, aponte com apontar().
        """
        l = [int(str(i).lstrip("Xx")) for i in ids] if ids else self._por_ver()
        casos = []
        for i in l:
            x = self.C[i - 1]
            o = [NOMES[o["tipo"]] for o in self.O if self._cobre(o, x)]
            e = self._de_outra_subfase(x)
            casos.append((f"X{i} [{', '.join(o) or (self._nome(e) if e else 'sem obra')}]  {self._quem(x)}"[:74], x["p"], comprimento(x["agua"]) if x["agua"] else 0))
        arq, lote = self._folha(casos, f"cruzamentos_{lado:.0f}m", pagina, colunas, linhas, px, lado)
        k = colunas * linhas
        return dict(arquivo=arq, paginas=math.ceil(len(casos) / k), cruzamentos=[f"X{i}" for i in l[(pagina - 1) * k:pagina * k]])

    def marcar_vistos(self, ids, observacao=""):
        """Registra os cruzamentos que você olhou de verdade: ["X1", "X2"] ou "X1-X9"."""
        for i in [ids] if isinstance(ids, (str, int)) else ids:
            a = [int(z.strip().lstrip("Xx")) for z in str(i).split("-")]
            for n in range(a[0], a[-1] + 1):
                if 1 <= n <= len(self.C):
                    self.est["vistas"][self._lugar(self.C[n - 1])] = observacao or "conferido"
        self._guardar()
        return dict(por_ver=[f"X{i}" for i in self._por_ver()][:20])

    def ver(self, x=None, janela=None, centro=None, lado=None, vetor=True, px=1000):
        """Imagem de um cruzamento (x="X7"), de um apontamento (x=12), de uma janela, de um centro em metros, ou da área inteira. Os pixels do arquivo servem de ponto=, com vista=, em apontar().

        Círculo branco: flag já feita. vetor=False dá a imagem limpa.
        """
        if isinstance(x, int):
            a = next((a for a in self.est["ap"] if a["n"] == x), None)
            if not a:
                return dict(erro=f"Apontamento {x} não existe.")
            centro, lado = self._centro(a), lado or 100.0
        elif x:
            c = self.C[int(str(x).lstrip("Xx")) - 1]
            centro, lado = c["p"], lado or max(100.0, 1.8 * (comprimento(c["agua"]) if c["agua"] else 0))
        return self._vista(janela, centro, lado, vetor, px, [(self._centro(a), "#ffffff", str(a["n"])) for a in self.est["ap"] if a["sit"] == "flag"])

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
        s = self.situacao()
        pend = {k: s[k] for k in ("a_triar", "cruzamentos_por_ver") if s[k]}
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
            c.beginEditCommand("Agente revisor de interseção")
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
        return dict(flags=dict(feitas), total=sum(feitas.values()), substituidas=tirou, salvo=salvar, pendencias=pend, vetores_intactos=intacta,
                    mudou_desde_o_inicio=antes != self.est["impressao"], relatorio=self.relatorio())

    def relatorio(self):
        """relatorio_revisao.md na pasta de trabalho."""
        s, ap = self.situacao(), self.est["ap"]
        t = ["# Relatório da revisão da interseção de hidrografia com transporte", "", f'Modelo: {s["modelo"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}. Área: {dec(self._area().area() / 1e6, 2)} km².',
             "Cruzamentos: " + ", ".join(f"{n} {k}" for k, n in s["cruzamentos"].items()) + ". Obras no banco: " + (", ".join(f"{n} {k}" for k, n in s["obras"].items()) or "nenhuma") + ".",
             f'Fontes consultadas: {", ".join(s["fontes_lidas"]) or "nenhuma"}. Cruzamentos olhados: {len(self.C) - s["cruzamentos_por_ver"]} de {len(self.C)}. Checagens feitas: {", ".join(s["checagens_feitas"]) or "nenhuma"}.',
             self._texto_imagem(), "Prioridade das fontes nos atributos: dado oficial, depois carta antiga do Exército, depois dado não oficial. O lugar das obras se confere pela imagem.",
             "As camadas de via, ferrovia, hidrografia e elemento viário não foram alteradas pelo revisor.", "", "## Flags", "", "| Nº | Camada | Código | Feição | O que está errado | Como foi achado |", "|---|---|---|---|---|---|"]

        def como(x):
            return "visto na imagem" if x["origem"] == "olho" else "regra" if x["grav"] == "erro" else "indicado por regra, conferido na imagem" if x["sit"] == "flag" else "regra, sem conferência"
        for x in ap:
            if x["sit"] != "descartado":
                d = x["desc"].replace("|", "/")
                t.append(f'| {x["n"]} | aux_revisao_{x["tipo"]} | {x["cod"]} | {", ".join(x["fs"][:8])} | {"Confirmar: " if x["sit"] == "triar" else ""}{d} | {como(x)} |')
        fora = [x for x in ap if x["sit"] == "descartado"]
        t += ["", "Código da feição: R via, F ferrovia, H drenagem, L infra_elemento_viario_l, N passagem em nível; depois o fid.",
              "Erros de atributo da mesma feição ficam juntos num ponto só na camada.", "", "## Indicações descartadas", ""]
        t += [f'- {x["cod"]}, {", ".join(x["fs"][:4]) or "-"}: {x["desc"]}. Motivo: {x["motivo"]}' for x in fora] or ["Nenhuma."]
        t += ["", "## Observações dos cruzamentos", ""] + ([f"- {k}: {v}" for k, v in self.est["vistas"].items() if v != "conferido"] or ["Nenhuma."])
        t += self._texto_osm()
        with open(self._arq("relatorio_revisao.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return self._arq("relatorio_revisao.md")
