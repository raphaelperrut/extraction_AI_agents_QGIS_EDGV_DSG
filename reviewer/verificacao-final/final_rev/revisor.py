# -*- coding: utf-8 -*-
"""Revisor da verificação final: confere todas as camadas juntas e só escreve flags em aux_revisao_p, _l e _a.

As camadas da EDGV são abertas apenas para leitura: nada aqui as põe em edição. As rotinas finais do DSGTools são do executor.
"""
import collections
import math
import os
import re
import time
import uuid

from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsFields, QgsGeometry, QgsProject, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes
from qgis.PyQt.QtCore import QMetaType

from . import geometria as G
from .base import leia, limpo
from .comum import dec, r1
from .geometria import poligono, ponto
from .regras import Regras

MARCA = "final_rev"
CODIGOS = leia("codigos.json")


class Revisor(Regras):
    """Uma área de trabalho, com todas as camadas do projeto. O estado fica na pasta."""
    ESTADO = "revisao.json"

    def __init__(self, pasta, escala=None):
        self._abre(pasta, escala)
        self.est.setdefault("ap", [])
        self.est.setdefault("prox", 1)
        self.est.setdefault("feito", False)

    # ============================================================== preparo
    def definir(self, imagem=None, area=None, camadas=None, subfase_id=None, mdt=None, fator=1.0, teste=False):
        """Lê o projeto aberto e diz o que há nele.

        imagem: a ortoimagem ou o WMS que está no projeto. area: a moldura (padrão), outra camada, [xmin, ymin, xmax, ymax] em graus ou 'tela'.
        subfase_id: vai para a flag. mdt: raster aberto, para conferir os pontos cotados (fator=0.01 se está em centímetros). teste=True aceita imagem do Google; na produção, nunca.
        """
        t = time.time()
        moldura = area is None or isinstance(area, str) and "moldura" in area
        r = self._definir(imagem, area, camadas, teste)
        if "erro" in r:
            return r
        self.est["moldura"] = moldura
        if subfase_id is not None:
            self.est["subfase_id"] = int(subfase_id)
        if mdt:
            self.est["mdt"] = dict(camada=self._camada(mdt).id(), fator=float(fator))
        self.f = None
        self._ler()
        self.est["km2"] = round(self._area().area() / 1e6, 2)
        self.est["impressao"] = self._impressao()
        i = self.est["inventario"] = self._inventario()
        self._registra("definir", dict(imagem=self._camada(imagem).name() if imagem else None, km2=self.est["km2"], feicoes=i["feicoes"]))
        self._grava_estado()
        r.update(area_km2=self.est["km2"], modelo=f"{self.modelo['modelo']} {self.modelo['versao']}", **i)
        if len(self.est["revisao"]) < 3:
            r["aviso"] = "Faltam camadas aux_revisao no projeto. Se o banco não tem, criar_camadas_revisao(caminho)."
        r["segundos"] = round(time.time() - t, 1)
        return r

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
            w = QgsVectorFileWriter.create(caminho, campos, g, QgsCoordinateReferenceSystem("EPSG:4674"), QgsProject.instance().transformContext(), o)
            if w.hasError() != QgsVectorFileWriter.WriterError.NoError:
                raise RuntimeError(w.errorMessage())
            del w
            c = QgsVectorLayer(f"{caminho}|layername=aux_revisao_{s}", f"aux_revisao_{s}", "ogr")
            QgsProject.instance().addMapLayer(c)
            self.est["revisao"][s] = c.id()
        self._registra("criar_camadas_revisao", {})
        self._grava_estado()
        return dict(caminho=caminho)

    def _pronto(self):
        if not self.est["camadas"]:
            raise ValueError("Chame definir() antes.")
        if self.f is None:
            self._ler()

    # ========================================================== conferência
    def verificar(self):
        """Roda todas as regras em todas as camadas. O que é erro certo vira flag; o que depende de olhar vai para a triagem. O que você já decidiu fica."""
        t = time.time()
        self._pronto()
        self._ler()
        velhos = {x["chave"]: x for x in self.est["ap"] if x["origem"] == "regra"}
        novos = []
        for x in self._confere():
            v = velhos.get(x["chave"])
            y = {k: x[k] for k in ("cod", "grav", "desc", "fs", "wkt", "tipo", "centro", "campo", "dica", "chave")}
            y.update(origem="regra", n=v["n"] if v else self.est["prox"], sit=v["sit"] if v else "flag" if x["grav"] == "erro" else "triar", motivo=v.get("motivo") if v else None)
            if v and v.get("texto"):
                y["texto"] = v["texto"]
            self.est["prox"] += not v
            novos.append(y)
        self.est["ap"] = novos + [x for x in self.est["ap"] if x["origem"] != "regra"]
        self.est["feito"] = True
        b = self._cobertura()["buracos"]
        self.est["buracos"] = dict(n=len(b), m2=round(sum(x["g"].area() for x in b), 2))
        s = self._conta()
        self._registra("verificar", dict(flags=s["flags"], a_triar=s["a_triar"]))
        self._grava_estado()
        return dict(s, buracos=self.est["buracos"], segundos=round(time.time() - t, 1), area_km2=self.est["km2"])

    def _conta(self):
        a = self.est["ap"]
        return dict(flags=sum(x["sit"] == "flag" for x in a), a_triar=sum(x["sit"] == "triar" for x in a), descartados=sum(x["sit"] == "descartado" for x in a),
                    por_codigo=dict(sorted(collections.Counter(x["cod"] for x in a if x["sit"] != "descartado").items())))

    def apontamentos(self, cod=None, sit=None, limite=40, pagina=1):
        """Lista: sit 'flag', 'triar' ou 'descartado'; cod é o começo do código."""
        l = [x for x in self.est["ap"] if (not cod or x["cod"].startswith(cod)) and (not sit or x["sit"] == sit)]
        return dict(total=len(l), apontamentos=[dict(n=x["n"], cod=x["cod"], sit=x["sit"], desc=x.get("texto") or x["desc"], centro=x["centro"], feicoes=x["fs"][:4], dica=x.get("dica")) for x in l[(pagina - 1) * limite: pagina * limite]])

    # =============================================================== olhar
    def triagem(self, pagina=1, colunas=2, linhas=3, px=330):
        """Folha com os casos que dependem de olhar: à esquerda com as camadas, à direita só a imagem."""
        self._pronto()
        l = [x for x in self.est["ap"] if x["sit"] == "triar"]
        q = colunas * linhas
        aqui = l[(pagina - 1) * q: pagina * q]
        if not aqui:
            return dict(a_triar=len(l))
        return dict(arquivo=self._pranchas(aqui, f"triagem_{pagina}", colunas, linhas, px), a_triar=len(l), paginas=math.ceil(len(l) / q), casos=[dict(n=x["n"], cod=x["cod"], desc=x["desc"], dica=x.get("dica")) for x in aqui])

    def ver(self, janela=None, centro=None, lado=None, px=1100, vetor=True, n=None):
        """Figura para você olhar: a área toda, uma janela de janelas(), um lugar (centro em UTM, lado em metros) ou um apontamento (n)."""
        self._pronto()
        if n is not None:
            x = next((x for x in self.est["ap"] if x["n"] == n), None)
            if x is None:
                return dict(erro=f"Apontamento desconhecido: {n}")
            b = QgsGeometry.fromWkt(x["wkt"]).boundingBox()
            centro, lado = x["centro"], lado or min(3000, max(150, 1.6 * max(b.width(), b.height())))
        return self._ver([x for x in self.est["ap"] if x["sit"] != "descartado"], janela, centro, lado, px, vetor)

    def _decide(self, ns, sit, motivo=None, texto=None):
        ns = [ns] if isinstance(ns, int) else list(ns)
        por = {x["n"]: x for x in self.est["ap"]}
        for n in ns:
            if n in por:
                por[n].update(sit=sit, motivo=motivo or por[n].get("motivo"))
                if texto:
                    por[n]["texto"] = texto
        self._registra(sit, dict(ns=ns, motivo=motivo))
        self._grava_estado()
        return dict(self._conta(), desconhecidos=[n for n in ns if n not in por])

    def confirmar(self, ns, texto=None):
        """Você olhou e é erro. texto: o que dizer ao corretor, no lugar da descrição da regra."""
        return self._decide(ns, "flag", texto=texto)

    def descartar(self, ns, motivo):
        """Você olhou e não é erro. O motivo vai para o relatório."""
        return self._decide(ns, "descartado", motivo) if motivo else dict(erro="Diga o motivo.")

    def apontar(self, texto, ponto=None, linha=None, area=None, vista=None, feicoes=()):
        """Erro que você viu na imagem. Uma só geometria, em pixels da vista ou em UTM."""
        self._pronto()
        if sum(v is not None for v in (ponto, linha, area)) != 1 or not texto:
            return dict(erro="Diga o texto e uma geometria: ponto, linha ou area.")
        if ponto is not None:
            g, t = G.ponto(self._coord(ponto, vista)), "p"
        elif linha is not None:
            g, t = G.linha([self._coord(p, vista) for p in linha]), "l"
        else:
            a = [self._coord(p, vista) for p in area]
            g, t = poligono([a + [a[0]]]), "a"
        if not g.intersects(self._area().buffer(5, 2)):
            return dict(erro="O lugar está fora da área de trabalho.")
        feicoes = [feicoes] if isinstance(feicoes, str) else list(feicoes)
        longe = [k for k in feicoes if k not in self.f or self.f[k]["g"].distance(g) > 150]
        if longe:
            return dict(erro=f"Feição que não existe ou está a mais de 150 m do lugar: {longe}")
        n = self.est["prox"]
        self.est["prox"] += 1
        self.est["ap"].append(dict(n=n, cod="V01", grav="erro", desc=texto, fs=feicoes, wkt=g.asWkt(2), tipo=t, centro=r1(self._ponto_de(g, t)), campo=None, dica=None, chave=f"V{n}", origem="olho", sit="flag", motivo=None))
        self._registra("apontar", dict(n=n, texto=texto))
        self._grava_estado()
        return dict(n=n, **self._conta())

    def situacao(self):
        """Em que pé está a revisão."""
        self._pronto()
        j = self.janelas()
        return dict(area_km2=self.est["km2"], regras_rodadas=self.est["feito"], janelas=j["total"], janelas_por_ver=j["por_ver"], camadas_intactas=self._impressao() == self.est["impressao"], **self._conta())

    # ============================================================== flags
    def _nome_pasta(self):
        return os.path.basename(self.pasta).replace(" ", "_")[:40]

    def _montar(self):
        """Uma flag por apontamento. Os de atributo da mesma feição viram um ponto só."""
        por, out = collections.OrderedDict(), []
        for x in self.est["ap"]:
            if x["sit"] == "descartado":
                continue
            d = x["sit"] == "triar"
            if x["cod"][0] == "A" and len(x["fs"]) == 1:
                por.setdefault((x["fs"][0], d), []).append(x)
            else:
                out.append((x["tipo"], x["wkt"], [x], d))
        for (k, d), l in por.items():
            lote, tam = [], 0
            for x in l + [None]:
                t = len(x["desc"]) if x else 0
                if lote and (x is None or tam + t > 200):
                    out.append(("p", ponto(l[0]["centro"]).asWkt(2), lote, d))
                    lote, tam = [], 0
                if x:
                    lote.append(x)
                    tam += t
        return out

    def gravar_flags(self, mesmo_com_pendencias=False, salvar=False):
        """Escreve as flags em aux_revisao_p, _l e _a, em edição, para o operador conferir e salvar.

        Regravar troca só as flags deste agente que o corretor ainda não tocou. Não mexe em flag de outra pessoa.
        """
        self._pronto()
        pend = {}
        if not self.est["feito"]:
            pend["regras"] = "chame verificar()"
        c = self._conta()
        if c["a_triar"]:
            pend["a_triar"] = c["a_triar"]
        if n := self.janelas()["por_ver"]:
            pend["janelas_por_ver"] = n
        if pend and not mesmo_com_pendencias:
            return dict(erro="A revisão não terminou; conclua ou chame com mesmo_com_pendencias=True e explique ao operador.", pendencias=pend)
        if len(self.est["revisao"]) < 3:
            return dict(erro="Faltam camadas aux_revisao_p, _l ou _a.")
        cams = {t: self._camada(i) for t, i in self.est["revisao"].items()}
        for k in cams.values():
            if not k.isEditable() and not k.startEditing():
                return dict(erro=f"A camada {k.name()} não aceita edição.")
        tratadas, tirou, feitas = set(), 0, collections.Counter()
        for t, k in cams.items():
            sai = []
            for f in k.getFeatures():
                m = re.match(rf"{MARCA} \[(.*?)\]", str(limpo(f["observacao"]) or ""))
                if m and m.group(1) == self._nome_pasta():
                    if limpo(f["corrigido"]) in (1, True) or limpo(f["justificativa"]):
                        tratadas.add((t, str(f["descricao"])))
                    else:
                        sai.append(f.id())
            k.beginEditCommand("Agente revisor de verificação final")
            k.deleteFeatures(sai)
            tirou += len(sai)
        novas = collections.defaultdict(list)
        geo = next((x["at"]["geocodigo"] for x in self.f.values() if x["at"].get("geocodigo")), None)
        for t, wkt, l, duvida in self._montar():
            k = cams[t]
            d = ("Confirmar: " if duvida else "") + "; ".join(x.get("texto") or x["desc"] for x in l)
            d = d if len(d) <= 255 else d[:252] + "..."
            if (t, d) in tratadas:
                continue
            g = QgsGeometry.fromWkt(wkt)
            g.transform(self._tr(self.est["crs"], k.crs()))
            if t == "a" and not g.isGeosValid():
                g = QgsGeometry.collectGeometry([poligono(p) for p in G.partes_area(g.makeValid())])
            if QgsWkbTypes.isMultiType(k.wkbType()):
                g.convertToMultiType()
            f = QgsFeature(k.fields())
            f.setGeometry(g)
            fs = list(dict.fromkeys(v for x in l for v in x["fs"]))
            o = f"{MARCA} [{self._nome_pasta()}] {', '.join(dict.fromkeys(x['cod'] for x in l))} em {', '.join(fs[:6])}" + (f" e mais {len(fs) - 6}" if len(fs) > 6 else "")
            for n, v in dict(id=str(uuid.uuid4()), geocodigo=geo, descricao=d, corrigido=2, subfase_id=self.est.get("subfase_id"), observacao=o[:255]).items():
                i = k.fields().indexOf(n)
                if i >= 0 and v is not None:
                    f.setAttribute(i, False if n == "corrigido" and k.fields()[i].type() == QMetaType.Type.Bool else v)
            novas[t].append(f)
            feitas[t] += 1
        ruins = [cams[t].name() for t, l in novas.items() if not all(cams[t].addFeature(f) for f in l)]
        for k in cams.values():
            k.endEditCommand()
            k.triggerRepaint()
            if salvar and not k.commitChanges():
                ruins.append(f"{k.name()}: {'; '.join(k.commitErrors())}")
        ok = self._impressao() == self.est["impressao"]
        self.est["gravadas"] = dict(feitas)
        self.est["intactas"] = ok
        self._registra("gravar_flags", dict(flags=sum(feitas.values()), camadas_intactas=ok))
        self._grava_estado()
        return dict(flags=sum(feitas.values()), por_camada={cams[t].name(): n for t, n in feitas.items()}, trocadas=tirou, ja_tratadas=len(tratadas), falhas=ruins, camadas_intactas=ok, pendencias=pend or None)

    def relatorio(self):
        """relatorio_revisao.md na pasta de trabalho."""
        from . import __version__
        self._pronto()
        e, j, im = self.est, self.janelas(), self._imagem()
        t = ["# Revisão da verificação final", ""]
        if e.get("teste"):
            t += ["**TESTE: imagem do Google Satellite. Não serve para produção.**", ""]
        c = self._conta()
        t += [f"Agente revisor de verificação final, versão {__version__}. {self.modelo['modelo']} {self.modelo['versao']}, 1:{self.escala}. Área: {dec(e['km2'], 2)} km². Imagem: {im.name() if im else 'nenhuma'}.", "",
              f"Flags: {c['flags']}. Por confirmar: {c['a_triar']}. Descartados: {c['descartados']}. Janelas olhadas: {j['total'] - j['por_ver']} de {j['total']}.", "",
              f"Buracos na cobertura terrestre: {e.get('buracos', {}).get('n', '?')} ({dec(e.get('buracos', {}).get('m2', 0), 2)} m²).", "",
              f"Camadas da EDGV intactas depois da revisão: {'sim' if self._impressao() == e['impressao'] else 'NÃO'}.", "",
              "Este agente não roda as rotinas do DSGTools de geometria inválida e de vértice não compartilhado: isso é do executor.", "", "## Por código", "", "| Código | Regra | Flags | Por confirmar | Descartados |", "|---|---|---|---|---|"]
        q = collections.Counter((x["cod"], x["sit"]) for x in e["ap"])
        t += [f"| {k} | {CODIGOS.get(k, '')} | {q[k, 'flag']} | {q[k, 'triar']} | {q[k, 'descartado']} |" for k in sorted({x["cod"] for x in e["ap"]})]
        for tit, s in (("Flags", "flag"), ("Por confirmar", "triar"), ("Descartados", "descartado")):
            l = [x for x in e["ap"] if x["sit"] == s]
            if l:
                t += ["", f"## {tit}", ""] + [f"- {x['n']}. {x['cod']} em {x['centro']}: {x.get('texto') or x['desc']}" + (f" Motivo: {x['motivo']}" if x.get("motivo") else "") for x in l]
        i = e["inventario"]
        t += ["", "## Camadas", "", "| Camada | Feições na área |", "|---|---|"] + [f"| {k} | {v} |" for k, v in i["por_camada"].items()]
        t += ["", f"Vazias nesta área: {', '.join(i['vazias']) or 'nenhuma'}.", "", f"Fora do projeto: {', '.join(i['ausentes']) or 'nenhuma'}."]
        if getattr(self, "regras_puladas", None):
            t += ["", f"Regras oficiais que não puderam ser avaliadas: {len(self.regras_puladas)}."]
        with open(self._arq("relatorio_revisao.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return dict(arquivo=self._arq("relatorio_revisao.md"), **c)
