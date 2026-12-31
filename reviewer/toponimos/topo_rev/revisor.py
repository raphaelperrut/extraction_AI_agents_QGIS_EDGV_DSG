# -*- coding: utf-8 -*-
"""Revisor de topônimos: confere nome, tipo, lugar, repetição, fontes e carta antiga, e só escreve flags em aux_revisao_p, _l e _a.

As camadas de localidade e de topônimo fisiográfico são abertas apenas para leitura. Nada aqui chama startEditing() nelas.
"""
import collections
import hashlib
import json
import os
import re
import uuid

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QMetaType

from .base import GEO, leia, limpo
from .checagens import Checagens
from .comum import Comum, dec
from .geometria import comprimento, linha, poligono, ponto_em
from .duvidas import Duvidas

MARCA = "topo_rev"
LETRA = dict(llp_localidade_p="L", llp_localidade_a="LA", elemnat_toponimo_fisiografico_natural_p="R", elemnat_toponimo_fisiografico_natural_l="S")


class Revisor(Duvidas, Checagens, Comum):
    """Uma revisão: uma área, uma imagem, um banco. O estado fica na pasta.

    Código da feição: L e fid para localidade em ponto, LA para localidade em polígono, R para topônimo fisiográfico em ponto, S para linha de serra. F é nome de fonte.
    """
    ESTADO = "revisao.json"

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = leia("parametros.json"), leia("modelo_toponimos.json")
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, carta=None, mdt=None, camadas={}, fonte=None, revisao={}, modelo="2.0", fontes={}, fontes_lidas=[], subfase=None, impressao=None, ap=[], prox=1,
                        quadros={}, conferidos=[], registro=[], feitas=[])
        self.f, self.sem_geometria, self._novos, self._soltas = {}, [], [], set()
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

    def _antes(self):
        """O revisor não tem o que desfazer: as decisões se trocam com confirmar() e descartar()."""

    def _depois_da_fonte(self, rot):
        """Leitura de fonte refaz a comparação inteira."""
        self._novos = []
        self._ch_fontes()
        r = self._entra(self._codigos("F"))
        self._feito("fontes")
        self._guardar()
        return dict(a_confirmar=r["a_confirmar"], por_codigo=r["por_codigo"])

    def _meus_nomes(self):
        return [(k, x["at"].get("nome"), self._meio(x)) for k, x in self.f.items()] + [(f"F{k}", x["nome"], x["p"]) for k, x in self.est["fontes"].items()]

    def _geo(self, k):
        return self.f[k]["g"]

    # ============================================================ preparo
    def definir(self, banco="llp_localidade_p", imagem=None, area=None, carta=None, carta_rotulo=None, mdt=None, mdt_fator=1.0, subfase_id=None, teste=False):
        """Diz o que revisar.

        imagem: a que o operador abriu no QGIS, arquivo ou WMS. A do Google é recusada, salvo teste=True.
        banco: camada llp_localidade_p do banco; as outras e as de revisão, do mesmo banco, entram sozinhas.
        area: camada de moldura (usa a seleção, se houver), [xmin, ymin, xmax, ymax] em graus, ou "tela".
        carta, mdt: carta antiga georreferenciada e modelo do terreno, em raster, como no executor.
        """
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
        cams = {n: l[0].id() for n in LETRA if (l := acha(n))}
        falta = [n for n in LETRA if n not in cams and n != "llp_localidade_a"]
        if falta:
            return dict(erro=f"Faltam nesse banco: {', '.join(falta)}.")
        nomes = self._camada(cams["llp_localidade_p"]).fields().names()
        if "tipo" not in nomes or "nome" not in nomes:
            return dict(erro="A localidade não segue a EDGV Topo: faltam os atributos nome e tipo.")
        if self.est["fonte"] not in (None, fonte(ref)):  # outro banco: outra revisão
            self.est.update(ap=[], prox=1, quadros={}, conferidos=[], feitas=[], fontes={}, fontes_lidas=[], osm=[])
        self.est.update(camadas=cams, fonte=fonte(ref), modelo="2.0" if "geocodigo" in nomes else "1.4", revisao={})
        if imagem:
            ruim = self._define_imagem(imagem, teste)
            if ruim:
                return ruim
        if carta:
            c = self._camada(carta)
            if not c.crs().isValid():
                return dict(erro="A carta não tem sistema de coordenadas: georreferencie antes.")
            self.est["carta"] = dict(id=c.id(), rotulo=carta_rotulo or c.name())
        if mdt:
            self.est["mdt"] = dict(id=self._camada(mdt).id(), fator=mdt_fator)
        if subfase_id is not None:
            self.est["subfase"] = int(subfase_id)
        if area is not None and not self._le_area(area):
            return dict(erro="Área vazia.")
        if not self.est["area"]:
            return dict(erro="Informe a area.")
        for s in "pla":
            l = acha(f"aux_revisao_{s}") or p.mapLayersByName(f"aux_revisao_{s}")
            if l:
                self.est["revisao"][s] = l[0].id()
        self._ae = self._agua = None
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
        self.f, self.sem_geometria = {}, []
        for n, i in self.est["camadas"].items():
            for x in self._le(n, self._camada(i)):
                k = f"{LETRA[n]}{x['fid']}"
                if x["g"] is None:
                    self.sem_geometria.append(k)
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
        ap, f = self.est["ap"], self.f
        s = dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, localidades=sum(x["classe"] == "L" for x in f.values()), fisiograficos=sum(x["classe"] == "R" for x in f.values()), fontes_lidas=self.est["fontes_lidas"],
                 camadas_revisao=sorted(self.est["revisao"]), flags=sum(x["sit"] == "flag" for x in ap), a_triar=len(self._abertos()), descartados=sum(x["sit"] == "descartado" for x in ap),
                 por_conferir_na_imagem=sum(k not in self.est["conferidos"] for k in f) if self.est["imagem"] else 0, checagens_feitas=self.est["feitas"])
        if self.est["carta"]:
            j = self.janelas("carta")
            s.update(quadros_da_carta=j["total"], quadros_por_ler=j["por_ver"])
        falta = [n for n in ("area_edificada", "agua") if not self._acha(self.par["camadas"][n])]
        if falta:
            s["aviso_camadas"] = f"Não abertas: {', '.join(falta)}. Ficam de fora as regras de área edificada sem nome, localidade na água e praia longe da água."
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
        novos = [x for x in self._novos if x["tipo"] != "p" or self._dentro(x["geom"]) or self._borda(x["geom"]) <= 200]  # até 200 m fora entra, para a flag do que passou da moldura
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
        """Tudo o que não depende de fonte nem de imagem: geometria, moldura, repetição, atributos, forma do nome, tipo contra o nome, água, relevo e o que ficou sem nome."""
        self._carrega()
        self._novos = []
        self._ch_regras()
        self._ch_duvidas()
        r = self._entra(self._codigos("G", "T", "A", "N", "P", "S") | {"Q01"})
        self._feito("regras")
        self._guardar("verificar", **{k: r[k] for k in ("erros", "a_confirmar")})
        return dict(feicoes=len(self.f), **r)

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

    def _itens(self):
        l = [(f"{k} {x['at'].get('nome')}", x["classe"], x["forma"], x["pts"]) for k, x in self.f.items()]
        return l + [(f"F{k} {x['nome']}", "F", "p", [x["p"]]) for k, x in self.est["fontes"].items() if k in self._soltas]

    def triagem(self, pagina=1, ns=None, colunas=4, linhas=3, px=300, lado=1400.0):
        """Folha com os apontamentos a confirmar, cada um no centro, em vermelho, com os nomes do banco e as fontes sem par em volta. Olhe e chame confirmar() ou descartar()."""
        l = [[x] for x in self.est["ap"] if x["n"] in ([ns] if isinstance(ns, int) else ns)] if ns else self._abertos()
        if not l:
            return dict(a_triar=0)
        n = colunas * linhas
        r = self._painel([(f"n {g[0]['n']} {g[0]['cod']}", ("", "G", "p", [self._centro(g[0])])) for g in l], "triagem", pagina, colunas, linhas, px, lado)
        return dict(r, a_triar=len(l), itens=[dict(n=g[0]["n"], cod=g[0]["cod"], feicoes=g[0]["fs"], desc="; ".join(dict.fromkeys(y["desc"] for y in g)), centro=[round(q, 1) for q in self._centro(g[0])]) for g in l[(pagina - 1) * n: pagina * n]])

    def ver_toponimos(self, ids=None, pagina=1, colunas=4, linhas=3, px=300, lado=700.0):
        """Folha com os topônimos do banco, cada um no centro de um quadro da imagem. Sem ids, os que você ainda não conferiu."""
        l = [ids] if isinstance(ids, str) else ids or [k for k in self.f if k not in self.est["conferidos"]]
        return self._painel([(f"{k} {self.f[k]['at'].get('nome')} [{self._nome_tipo(self.f[k]['classe'], self.f[k]['at'].get('tipo'))}]", (f"{k} {self.f[k]['at'].get('nome')}", self.f[k]["classe"], self.f[k]["forma"], self.f[k]["pts"])) for k in l if k in self.f],
                            "toponimos", pagina, colunas, linhas, px, lado)

    def conferidos(self, ids):
        """A posição destes foi olhada na imagem. O que estava errado, use apontar()."""
        l = [ids] if isinstance(ids, str) else list(ids)
        ruim = [k for k in l if k not in self.f]
        if ruim:
            return dict(erro="Não existe.", ids=ruim)
        self.est["conferidos"] = sorted(set(self.est["conferidos"]) | set(l))
        self._guardar("conferidos", quantos=len(l))
        return dict(por_conferir=sum(k not in self.est["conferidos"] for k in self.f))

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
        r = self._decide(ns, "flag", "conferido na imagem ou na fonte")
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
        longe = {k: round(self._geo(k).distance(onde)) for k in feicoes if k in self.f and self._geo(k).distance(onde) > 1500}
        if longe:
            return dict(erro="A feição citada está longe do lugar apontado; confira a vista usada.", distancia_m=longe)
        n = self.est["prox"]
        self.est["prox"] += 1
        self.est["ap"].append(dict(n=n, cod="V01", grav="erro", tipo=t, geom=list(g[0]) if t == "p" else [list(q) for q in g], fs=list(feicoes), campo=campo, desc=descricao, sit="flag",
                                   origem="olho", motivo="visto na imagem"))
        self._guardar("apontar", n=n, descricao=descricao)
        return dict(n=n)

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
            l.sort(key=lambda x: (x["cod"] == "A03", x["cod"] != "N01", x["cod"]))  # a forma do nome diz o esperado; o "incomum" por último, porque a fonte explica melhor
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

    @staticmethod
    def _no_banco(v):
        """'L12' -> 'llp_localidade_p 12'; o que não é código de feição fica como está."""
        m = re.fullmatch(r"([LRSA]+)(\d+)", v)
        return f"{next((n for n, x in LETRA.items() if x == m.group(1)), m.group(1))} {m.group(2)}" if m else v

    def _nome_pasta(self):
        return os.path.basename(self.pasta).replace(" ", "_")[:40]

    def gravar_flags(self, mesmo_com_pendencias=False, salvar=False):
        """Escreve as flags em aux_revisao_p, _l e _a, em edição, para o operador conferir e salvar.

        Regravar troca só as flags deste agente que o corretor ainda não tocou. Não mexe em flag de outra pessoa.
        """
        s = self.situacao()
        pend = {k: s[k] for k in ("a_triar", "por_conferir_na_imagem", "quadros_por_ler") if s.get(k)}
        falta = [x for x in ("regras", "fontes") if x not in self.est["feitas"]]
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
            c.beginEditCommand("Agente revisor de topônimos")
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
            onde = ", ".join(self._no_banco(v) for v in fs[:4])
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
        return dict(flags=dict(feitas), total=sum(feitas.values()), substituidas=tirou, salvo=salvar, pendencias=pend, toponimos_intactos=intacta,
                    mudou_desde_o_inicio=antes != self.est["impressao"], relatorio=self.relatorio())

    def relatorio(self):
        """relatorio_revisao.md na pasta de trabalho."""
        s, ap = self.situacao(), self.est["ap"]
        t = ["# Relatório da revisão de topônimos", ""] + (["**TESTE: imagem do Google ao fundo. Não serve de produto.**", ""] if self.est.get("teste") else []) + [f'Modelo: {s["modelo"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}. Área: {dec(self._area().area() / 1e6, 2)} km².',
             f'Localidades: {s["localidades"]}. Topônimos fisiográficos: {s["fisiograficos"]}. Fontes consultadas: {", ".join(s["fontes_lidas"]) or "nenhuma"}. Conferidos na imagem: {len(self.f) - s["por_conferir_na_imagem"] if self.est["imagem"] else 0} de {len(self.f)}.'
             + (f' Carta antiga: {s["quadros_da_carta"] - s["quadros_por_ler"]} de {s["quadros_da_carta"]} quadros lidos.' if self.est["carta"] else " Sem carta antiga."),
             f'Checagens feitas: {", ".join(s["checagens_feitas"]) or "nenhuma"}.',
             "As camadas de topônimos não foram alteradas pelo revisor.", "", "## Flags", "", "| Nº | Camada | Código | Feição | O que está errado | Como foi achado |", "|---|---|---|---|---|---|"]

        def como(x):
            return "visto na imagem" if x["origem"] == "olho" else "regra" if x["grav"] == "erro" else "indicado por regra ou fonte, conferido" if x["sit"] == "flag" else "regra, sem conferência"
        for x in ap:
            if x["sit"] != "descartado":
                d = x["desc"].replace("|", "/")
                t.append(f'| {x["n"]} | aux_revisao_{x["tipo"]} | {x["cod"]} | {", ".join(x["fs"][:8])} | {"Confirmar: " if x["sit"] == "triar" else ""}{d} | {como(x)} |')
        fora = [x for x in ap if x["sit"] == "descartado"]
        t += ["", "Código da feição: L localidade em ponto, LA em polígono, R topônimo fisiográfico em ponto, S linha de serra; depois o fid. F é nome de fonte.",
              "Erros de atributo da mesma feição ficam juntos num ponto só na camada.", "", "## Indicações descartadas", ""]
        t += [f'- {x["cod"]}, {", ".join(x["fs"][:4]) or "-"}: {x["desc"]}. Motivo: {x["motivo"]}' for x in fora] or ["Nenhuma."]
        t += ["", "## Consultas ao OpenStreetMap", ""] + self._linhas_osm()
        t += ["", "## Observações dos quadros", ""] + ([f"- {k}: {v}" for q in self.est["quadros"].values() for k, v in q["vistas"].items() if v != "conferida"] or ["Nenhuma."])
        with open(self._arq("relatorio_revisao.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return self._arq("relatorio_revisao.md")
