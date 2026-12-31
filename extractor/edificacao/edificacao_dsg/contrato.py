# -*- coding: utf-8 -*-
"""O que é do executor e o que é do revisor.

gravar() para só pelo que o executor tem de resolver (TRAVA). O resto volta em para_o_revisor e não impede a gravação.
Dúvida não interrompe o trabalho: duvida() a deixa escrita em observacao, na feição mais próxima, e o revisor a traz para a triagem.
Este arquivo é igual em todos os executores que o usam.
"""
import json
import re

from qgis.core import NULL, QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle

MARCA = "duvida: "


class Contrato:
    TRAVA = ("erros", "janelas_por_ver")
    GUARDA = ()                     # onde ficam as feições do trabalho, em self.est

    # o que muda de um agente para outro
    def _onde(self, k):
        """Um ponto da feição k do trabalho, em metros, ou None."""
        s, n = str(k), re.sub(r"^\D+", "", str(k))
        for g in self.GUARDA:
            d = self.est.get(g) or {}
            x = d.get(s) or d.get(n)
            if x:
                return self._meio_de(next(x[c] for c in ("pts", "linha", "p", "geom") if x.get(c)))
        return None

    @staticmethod
    def _meio_de(x):
        while not isinstance(x[0], (int, float)):
            x = x[0] if isinstance(x[0][0], (list, tuple)) else x[len(x) // 2]
        return x

    def _camadas_gravadas(self):
        return [self._camada(i) for i in self.est["destino"].values()]

    # ------------------------------------------------------------ gravação
    def _divide(self, pend):
        """(o que impede de gravar, o que vai para o revisor)"""
        if self.est.get("so_flags"):                       # o corretor mexe só no que a flag aponta: não olha a área de novo
            pend = {k: x for k, x in pend.items() if k != "janelas_por_ver"}
        rev = {k: x for k, x in pend.items() if k not in self.TRAVA}
        if self.est.get("duvidas"):
            rev["duvidas"] = len(self.est["duvidas"])
        self.est["para_o_revisor"] = rev
        return {k: x for k, x in pend.items() if k in self.TRAVA}, rev

    def _abriu(self, janela):
        """A janela foi desenhada para olhar: conta como vista."""
        if janela and janela not in self.est["vistas"]:
            self.est["vistas"][janela] = "aberta"
            self._guardar()

    def duvida(self, onde, texto, vista=None):
        """Deixa uma pergunta para o revisor. onde: código da feição (ou lista), ou um ponto [x, y] em metros, ou em pixels com vista="..."."""
        l = onde if isinstance(onde, (list, tuple, set)) and not (len(onde) == 2 and all(isinstance(q, (int, float)) for q in onde) and (vista or max(map(abs, onde)) > 1e5)) else [onde]
        novas = []
        for k in l:
            p = self._coord(k, vista) if isinstance(k, (list, tuple)) else self._onde(k)
            if p is None:
                return dict(erro=f"{k} não existe.")
            novas.append(dict(p=[round(float(p[0]), 2), round(float(p[1]), 2)], texto=str(texto)))
        self.est.setdefault("duvidas", []).extend(novas)
        self._guardar("duvida", onde=str(onde), texto=texto)
        return dict(duvidas=len(self.est["duvidas"]))

    def _poe_duvidas(self):
        """Escreve cada dúvida na feição gravada mais próxima. Chamar com as camadas em edição, antes de salvar. Devolve as que ficaram sem feição por perto."""
        self._limpa_duvidas()
        if not self.est.get("duvidas"):
            return []
        sem, cam = [], [c for c in self._camadas_gravadas() if c is not None and c.fields().indexOf("observacao") >= 0]
        for d in self.est["duvidas"]:
            p, raio, melhor = d["p"], self.escala * .004, None
            for c in cam:
                t = self._tr(self.est["crs"], c.crs())
                for f in c.getFeatures(QgsFeatureRequest().setFilterRect(t.transformBoundingBox(QgsRectangle(p[0] - raio, p[1] - raio, p[0] + raio, p[1] + raio)))):
                    g = QgsGeometry(f.geometry())
                    g.transform(self._tr(c.crs(), self.est["crs"]))
                    m = (round(g.distance(QgsGeometry.fromPointXY(QgsPointXY(*p))), 2), g.type().value)
                    if m[0] <= raio and (melhor is None or m < melhor[0]):
                        melhor = (m, c, f)
            if melhor is None:
                sem.append(d)
                continue
            _, c, f = melhor
            k = c.fields().indexOf("observacao")
            v, tam = f[k], c.fields()[k].length() or 255
            v = "" if v is None or v == NULL else str(v)
            if d["texto"][:60] not in v and (c.isEditable() or c.startEditing()):
                c.changeAttributeValue(f.id(), k, (v + "; " if v else "")[:tam // 2] + (MARCA + d["texto"])[:tam - min(len(v) + 2 if v else 0, tam // 2)])
        if sem:
            self.est["para_o_revisor"]["duvidas_sem_feicao"] = [f"{d['texto']} (x {d['p'][0]:.0f}, y {d['p'][1]:.0f})" for d in sem]
        return sem

    def _limpa_duvidas(self):
        """No modo corretor a dúvida antiga já passou pelo revisor e virou flag ou descarte: sai de observacao, para não voltar na próxima revisão."""
        if not self.est.get("so_flags"):
            return
        a = self._area()
        for c in self._camadas_gravadas():
            k = c.fields().indexOf("observacao") if c is not None else -1
            if k < 0:
                continue
            t = self._tr(c.crs(), self.est["crs"])
            for f in list(c.getFeatures(QgsFeatureRequest().setFilterExpression(f"\"observacao\" like '%{MARCA}%'"))):
                g = QgsGeometry(f.geometry())
                g.transform(t)
                if g.intersects(a) and (c.isEditable() or c.startEditing()):
                    c.changeAttributeValue(f.id(), k, str(f[k]).split(MARCA)[0].strip().rstrip(";").strip() or NULL)

    def _conta_ao_revisor(self, arq):
        """Acrescenta ao relatório o que ficou para o revisor."""
        rev = self.est.get("para_o_revisor") or {}
        if rev:
            with open(arq, encoding="utf-8") as f:
                x = f.read().split("\n## Para o revisor\n")[0].rstrip()
            with open(arq, "w", encoding="utf-8") as f:
                f.write(x + "\n\n## Para o revisor\n\n" + "\n".join(f"- {k.replace('_', ' ')}: " + ("sim" if v is True else "; ".join(map(str, v)) if isinstance(v, list) else str(v)) for k, v in rev.items()) + "\n")
        return arq

    # ------------------------------------------------------------ divisa entre blocos
    def pontos_da_divisa(self, camada="divisa_vizinhos"):
        """Onde as linhas dos blocos vizinhos já prontos chegam à divisa, no sistema do trabalho: [(ponto, camada, atributos)]."""
        l = QgsProject.instance().mapLayersByName(camada)
        if not l:
            return []
        t, out = self._tr(l[0].crs(), self.est["crs"]), []
        for f in l[0].getFeatures():
            q = t.transform(f.geometry().asPoint())
            out.append(((round(q.x(), 2), round(q.y(), 2)), f["camada"], json.loads(f["atributos"] or "{}")))
        return out
