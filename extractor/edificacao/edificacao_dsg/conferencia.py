# -*- coding: utf-8 -*-
"""Conferência final do executor com o DSGTools: geometrias inválidas e vértices não compartilhados, só na área de trabalho.

As rotinas oficiais apontam, em cópias na memória; a correção é feita aqui, na camada em edição, só onde a edificação participa.
"""
import collections
import math

from qgis.core import QgsApplication, QgsFeature, QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsVectorLayer, QgsWkbTypes

from .geometria import ponto

INVALIDA = "dsgtools:identifyandfixinvalidgeometries"
CRUZAMENTO = "dsgtools:identifyunsharedvertexonintersectionsalgorithm"
BORDA = "dsgtools:identifyunsharedvertexonsharededgesalgorithm"
VOLTAS = 4
IGUAL = 1e-5  # fração da folga em que dois vértices são o mesmo


def lugar(g, q):
    """(distância à borda, índice onde inserir, distância ao vértice mais próximo, índice dele), na unidade da camada.

    Conta própria porque closestSegmentWithContext() tem tolerância fixa de 1e-8 ao quadrado: em graus isso dá 11 m e ele pode devolver o lado errado.
    """
    borda, inserir, vert, perto, i = math.inf, -1, math.inf, -1, 0
    partes = g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()]
    if g.type().value == 1:
        partes = [[x] for x in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()])]
    for parte in partes:
        for anel in parte:
            for j, b in enumerate(anel):
                d = math.hypot(b.x() - q.x(), b.y() - q.y())
                if d < vert:
                    vert, perto = d, i + j
                if j:
                    a = anel[j - 1]
                    dx, dy = b.x() - a.x(), b.y() - a.y()
                    m = dx * dx + dy * dy
                    t = max(0.0, min(1.0, ((q.x() - a.x()) * dx + (q.y() - a.y()) * dy) / m)) if m else 0.0
                    d = math.hypot(a.x() + t * dx - q.x(), a.y() + t * dy - q.y())
                    if d < borda:
                        borda, inserir = d, i + j
            i += len(anel)
    return borda, inserir, vert, perto


class Conferencia:
    def _instalado(self):
        return all(QgsApplication.processingRegistry().algorithmById(a) for a in (INVALIDA, CRUZAMENTO, BORDA))

    def _folga(self, crs):
        """Distância, na unidade da camada, em que dois vértices são o mesmo lugar."""
        return self.par["vertice_perto_m"]["valor"] / (111320.0 if crs.isGeographic() else 1.0)

    def _copia(self, c, ids):
        """Cópia da camada na memória, no sistema dela, com as feições pedidas."""
        k = QgsVectorLayer(f"{QgsWkbTypes.displayString(c.wkbType())}?field=fid_origem:int8", c.name(), "memory")
        k.setCrs(c.crs())
        novas = []
        for f in c.getFeatures(QgsFeatureRequest().setFilterFids(ids)):
            n = QgsFeature(k.fields())
            n.setGeometry(f.geometry())
            n.setAttributes([f.id()])
            novas.append(n)
        k.dataProvider().addFeatures(novas)
        k.updateExtents()
        return k

    @staticmethod
    def _aponta(alg, **p):
        import processing
        return [QgsGeometry(f.geometry()) for f in processing.run(alg, dict(p, SELECTED=False, FLAGS="memory:"))["FLAGS"].getFeatures()]

    def _na_area_de(self, crs):
        a = QgsGeometry(self._area())
        a.transform(self._tr(self.est["crs"], crs))
        return a

    def _minhas(self):
        """{camada do banco: ids das feições que tocam a área}"""
        return {n: [x["fid"] for x in self._le(n, self._camada(i)) if x["g"] is not None] for n, i in self.est["destino"].items()}

    def _falso(self, n, fid):
        """A rotina aponta, mas a feição está certa: o validador do QGIS perde precisão em graus e acusa laço entre lados na mesma reta.
        Só é falso quando o GEOS aceita a forma como está e os dois validadores a aceitam em metros."""
        c = self._camada(self.est["destino"][n])
        g = QgsGeometry(c.getFeature(fid).geometry())
        if not c.crs().isGeographic() or not g.isGeosValid():
            return False
        g.transform(self._tr(c.crs(), self.est["crs"]))
        return g.isGeosValid() and not g.validateGeometry()

    def _invalidas(self, minhas):
        """{camada: ids}, sem os alarmes falsos, que vão para self._falsas."""
        out, self._falsas = collections.defaultdict(list), set()
        for n, ids in minhas.items():
            if not ids:
                continue
            c = self._camada(self.est["destino"][n])
            k = self._copia(c, ids)
            area = self._na_area_de(c.crs())
            fs = list(k.getFeatures())
            for g in self._aponta(INVALIDA, INPUT=k, IGNORE_CLOSED=False, TYPE=False):
                if g.isEmpty() or not g.intersects(area):
                    continue
                fid = min(fs, key=lambda f: f.geometry().distance(g))["fid_origem"]
                if self._falso(n, fid):
                    self._falsas.add((n, fid))
                elif fid not in out[n]:
                    out[n].append(fid)
        return out

    def _conserta(self, n, fid):
        """Geometria consertada pela rotina oficial, ou None se ela não resolve numa feição só."""
        import processing
        c = self._camada(self.est["destino"][n])
        k = self._copia(c, [fid])
        k.startEditing()
        processing.run(INVALIDA, dict(INPUT=k, SELECTED=False, IGNORE_CLOSED=False, TYPE=True, FLAGS="memory:"))
        gs = [QgsGeometry(f.geometry()) for f in k.getFeatures()]
        if len(gs) != 1 or gs[0].isEmpty() or not gs[0].isGeosValid():
            return None
        if QgsWkbTypes.isMultiType(c.wkbType()):
            gs[0].convertToMultiType()
        return gs[0] if gs[0].wkbType() == c.wkbType() else None

    def _vizinhas(self, minhas):
        """Cópias das camadas anteriores no fluxo, só com o que encosta nas edificações: {id da camada: cópia}."""
        out = {}
        gs = [x["g"] for n in minhas if n.endswith("_a") for x in self._le(n, self._camada(self.est["destino"][n])) if x["g"] is not None]
        nomes = [x for letra in "RFH" for x in ((self.est.get("camadas_limite") or {}).get(letra) or self.par["linhas"][letra])]
        for c in {c.id(): c for c in self._acha(nomes + self.par["agua"]) + self._camadas_edificada()}.values():
            t, ids = self._tr(self.est["crs"], c.crs()), set()
            for g in gs:
                h = g.buffer(1.0, 2)
                h.transform(t)
                ids |= {f.id() for f in c.getFeatures(QgsFeatureRequest().setFilterRect(h.boundingBox())) if f.geometry().intersects(h)}
            if ids:
                out[c.id()] = self._copia(c, sorted(ids))
        return out

    def _nao_compartilhados(self, minhas, vizinhas):
        """Pontos em que falta vértice: {id da camada: {fid: [ponto]}}, nas minhas feições e nas vizinhas que encostam ou cruzam com elas."""
        faltam = collections.defaultdict(lambda: collections.defaultdict(list))
        copias = {self._camada(self.est["destino"][n]).id(): self._copia(self._camada(self.est["destino"][n]), ids) for n, ids in minhas.items() if n.endswith("_a") and ids}
        if not copias:
            return faltam
        proprias = set(copias)
        crs = next(iter(copias.values())).crs()
        area, eps = self._na_area_de(crs), self._folga(crs)
        for i, v in vizinhas.items():
            if v.crs() != crs:
                t = self._tr(v.crs(), crs)
                k = QgsVectorLayer(f"{QgsWkbTypes.displayString(v.wkbType())}?field=fid_origem:int8", v.name(), "memory")
                k.setCrs(crs)
                l = []
                for f in v.getFeatures():
                    n = QgsFeature(f)
                    g = QgsGeometry(f.geometry())
                    g.transform(t)
                    n.setGeometry(g)
                    l.append(n)
                k.dataProvider().addFeatures(l)
                v = k
            copias[i] = v
        lin = [k for k in copias.values() if k.geometryType().value == 1]
        pol = [k for k in copias.values() if k.geometryType().value == 2]
        marcas = self._aponta(CRUZAMENTO, INPUT_POINTS=[], INPUT_LINES=lin, INPUT_POLYGONS=pol) + self._aponta(BORDA, INPUT_LINES=lin, INPUT_POLYGONS=pol, SEARCH_RADIUS=eps)
        vistos = set()
        for g in marcas:
            if g.isEmpty() or not g.intersects(area):
                continue
            q = QgsPointXY(g.vertexAt(0))
            if (z := (round(q.x() / eps * 1e4), round(q.y() / eps * 1e4))) in vistos:
                continue
            vistos.add(z)
            caixa, aqui, minha = ponto((q.x(), q.y())).buffer(eps * 2, 1).boundingBox(), [], False
            for i, k in copias.items():
                for f in k.getFeatures(QgsFeatureRequest().setFilterRect(caixa)):
                    borda, _, vert, _ = lugar(f.geometry(), q)
                    if borda <= eps:
                        minha = minha or i in proprias
                        if vert > eps * IGUAL:
                            aqui.append((i, f["fid_origem"]))
            for i, fid in aqui if minha else []:
                faltam[i][fid].append(q)
        return faltam

    def _poe_vertices(self, c, fid, pontos, crs):
        """Insere na feição o vértice que falta. Se já há um vértice a menos da folga, ele vai para o ponto. Devolve quantos entraram."""
        k, eps, t = 0, self._folga(c.crs()), self._tr(crs, c.crs())
        g = QgsGeometry(c.getFeature(fid).geometry())
        for q in pontos:
            q = q if crs == c.crs() else t.transform(q)
            _, inserir, vert, i = lugar(g, q)
            if vert > eps * IGUAL:
                k += bool(g.moveVertex(q.x(), q.y(), i) if vert <= eps else g.insertVertex(q.x(), q.y(), inserir))
        return k if k and g.isGeosValid() and c.changeGeometry(fid, g) else 0

    def _estado_final(self, minhas):
        inv = self._invalidas(minhas)
        return inv, self._nao_compartilhados(minhas, self._vizinhas(minhas)) if not inv else {}

    def conferencia_final(self, vizinhas=True, salvar=False):
        """Último passo do executor, depois de gravar(): roda no banco, só na área de trabalho, as duas rotinas do DSGTools que o operador roda
        (geometrias inválidas e vértices não compartilhados), corrige e roda de novo até zerar. Deixa em edição; salvar=True salva edificação e depósito.

        Onde a edificação cruza ou encosta na feição de outra subfase, o vértice que falta nela também entra, sem mudar a forma; o resultado e o
        relatório dizem quantos e em que camada, e ela fica em edição para o operador salvar. vizinhas=False só conta e não mexe nelas.
        """
        if not self.est["destino"]:
            return dict(erro="Diga o banco em definir(banco=...).")
        if self.est["apaga"] or any(x["mudou"] for x in self.est["ed"].values()):
            return dict(erro="Há mudança que ainda não foi para o banco: chame gravar() antes.")
        if not self._instalado():
            self.est["final"] = dict(feita=False)
            self._guardar("conferencia_final", feita=False)
            self.relatorio()
            return dict(erro="CONFERÊNCIA FINAL NÃO FEITA: o DSGTools não está instalado ou ativo neste QGIS. Peça ao operador para instalar e chame de novo; não dê o trabalho como pronto.")
        minhas = self._minhas()
        proprias = {self._camada(self.est["destino"][n]).id(): n for n in minhas}
        crs = self._camada(next(iter(self.est["destino"].values()))).crs()
        soma = lambda d: sum(len(p) for i, x in d.items() if i in proprias for p in x.values())
        inv, falta = self._estado_final(minhas)
        antes = dict(geometrias_invalidas=sum(map(len, inv.values())), vertices_nao_compartilhados=soma(falta))
        consertadas, postos, trancadas = 0, collections.Counter(), set()

        def abre(c):
            if c.id() not in trancadas and not c.isEditable() and not c.startEditing():
                trancadas.add(c.id())
            return c.id() not in trancadas

        if inv:
            for n, ids in inv.items():
                c = self._camada(self.est["destino"][n])
                if not abre(c):
                    return dict(erro=f"A camada {n} não aceita edição.")
                c.beginEditCommand("Conferência final: geometria inválida")
                for fid in ids:
                    g = self._conserta(n, fid)
                    if g is not None and c.changeGeometry(fid, g):
                        consertadas += 1
                c.endEditCommand()
            inv, falta = self._estado_final(minhas)
            antes["vertices_nao_compartilhados"] = soma(falta)
        for _ in range(VOLTAS):
            novos = 0
            for i, d in falta.items():
                c = self._camada(i)
                if (i not in proprias and not vizinhas) or not abre(c):
                    continue
                c.beginEditCommand("Conferência final: vértice não compartilhado")
                k = sum(self._poe_vertices(c, fid, p, crs) for fid, p in d.items())
                c.endEditCommand()
                postos[i] += k
                novos += k
            if not novos:
                break
            inv, falta = self._estado_final(minhas)
        lidas = {n: {x["fid"]: x for x in self._le(n, self._camada(self.est["destino"][n])) if x["g"] is not None} for n in minhas}
        por_uid = {(n, x["uid"]): x for n, d in lidas.items() for x in d.values() if x["uid"]}
        for x in self.est["ed"].values():  # o trabalho passa a ter a forma que ficou no banco
            y = por_uid.get((x["db"]["cam"], x["db"]["uid"])) if x["db"] else None
            if y and x["forma"] == "a":
                x["pts"] = y["pts"]
        rot = {(x["db"]["cam"], x["db"]["uid"]): self._rot(k) for k, x in self.est["ed"].items() if x["db"]}
        nome = lambda n, fid: rot.get((n, lidas[n].get(fid, {}).get("uid")), f"{n} {fid}")
        resta = [dict(id=nome(n, fid), camada=n, problema="geometria inválida") for n, ids in inv.items() for fid in ids]
        resta += [dict(id=nome(proprias[i], fid), camada=proprias[i], problema="vértice não compartilhado") for i, d in falta.items() if i in proprias for fid in d]
        fim = dict(geometrias_invalidas=sum(map(len, inv.values())), vertices_nao_compartilhados=None if inv else soma(falta))
        if salvar and not resta:
            for n in minhas:
                c = self._camada(self.est["destino"][n])
                if c.isEditable() and not c.commitChanges():
                    return dict(erro=f"Falha ao salvar {n}.", detalhe=c.commitErrors())
        self.est["final"] = dict(feita=True, feicoes=sum(map(len, minhas.values())), antes=antes, geometrias_consertadas=consertadas, vertices_postos=sum(k for i, k in postos.items() if i in proprias), depois=fim, resta=resta,
                                 falsos_alarmes=[nome(n, fid) for n, fid in sorted(self._falsas)], postos_em_outra_subfase={self._camada(i).name(): k for i, k in postos.items() if k and i not in proprias},
                                 falta_em_outra_subfase={self._camada(i).name(): sum(map(len, d.values())) for i, d in falta.items() if i not in proprias})
        self._guardar("conferencia_final", antes=antes, depois=fim)
        self.relatorio()
        r = dict(self.est["final"], salvo=bool(salvar and not resta))
        if resta:
            r["aviso"] = "Ainda há o que corrigir: olhe a feição, refaça com corrigir(), grave e chame de novo."
        return r
