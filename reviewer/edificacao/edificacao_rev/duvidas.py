# -*- coding: utf-8 -*-
"""As dúvidas que o executor deixou em observacao ("duvida: ...") entram na triagem com o código Q01.

Este arquivo é igual em todos os revisores que o usam.
"""
from qgis.core import QgsFeatureRequest, QgsGeometry

MARCA_DUVIDA = "duvida: "


class Duvidas:
    def _camadas_com_duvida(self):
        """[(nome, camada)] das camadas revisadas."""
        if hasattr(self, "_id_camada"):
            return [(n, self._id_camada(n)) for n in self.par["camadas"].values() if isinstance(n, str)]
        return [(n, self._camada(i)) for n, i in self.est["camadas"].items()]

    def _duvidas_do_executor(self):
        """[(nome da camada, fid, ponto, texto)] na área."""
        out, area = [], self._area().buffer(5, 4)
        for n, c in self._camadas_com_duvida():
            if c is None or c.fields().indexOf("observacao") < 0:
                continue
            t = self._tr(c.crs(), self.est["crs"])
            for f in c.getFeatures(QgsFeatureRequest().setFilterExpression("\"observacao\" like '%duvida: %'")):
                g = QgsGeometry(f.geometry())
                if g.isEmpty():
                    continue
                g.transform(t)
                g = g.intersection(area)
                if g.isEmpty():
                    continue
                q = (g.interpolate(g.length() / 2) if g.type().value == 1 else g.pointOnSurface()).asPoint()
                out += [(n, f.id(), (q.x(), q.y()), x.strip().rstrip(";").strip()) for x in str(f["observacao"]).split(MARCA_DUVIDA)[1:]]
        return out

    def _ch_duvidas(self):
        """Pergunta do executor vira caso da triagem: o revisor confirma como flag ou descarta com motivo."""
        k = {(x.get("cam"), x.get("fid")): i for i, x in self.f.items() if isinstance(x, dict)}
        for n, fid, p, texto in self._duvidas_do_executor():
            self._novos.append(dict(cod="Q01", grav="conferir", tipo="p", geom=p, fs=[k[n, fid]] if (n, fid) in k else [], campo=None, desc=f"Dúvida do executor em {n} {fid}: {texto}"))
