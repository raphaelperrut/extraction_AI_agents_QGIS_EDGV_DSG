# -*- coding: utf-8 -*-
"""De onde vem cada dado: imagem em uso, fontes oficiais, cartas antigas do Exército e, só para consulta, o OpenStreetMap.

Regras do projeto:
- a geometria é a da imagem carregada no QGIS (arquivo local ou WMS); o Google Satellite só abre em modo de teste;
- atributo: dado oficial vale mais que carta antiga, que vale mais que dado não oficial;
- nenhuma geometria do OpenStreetMap entra na rede: ele aparece como referência e o agente desenha sobre a imagem.
"""
import collections
import json
import math
import os
import re
import time

import numpy as np
from osgeo import gdal, ogr
from qgis.core import QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorLayer
from qgis.PyQt.QtCore import QUrl

from . import atributos as A
from .rede import comprimento, ponto_em, projeta, simplifica

OPERADOR, IMAGEM, OFICIAL, CARTA, NAO_OFICIAL, NADA = 5, 4, 3, 2, 1, 0
_OFICIAIS = re.compile(r"^(oficial\b|dnit|ibge|bc ?\d+|ana\b|anp|anac|antaq|antt|epe|der\b|agesul|inde\b|snv|prefeitura|munic[ií]pio|governo|concession[aá]ria)", re.I)
_CARTAS = re.compile(r"^(carta|bdgex|dsg|ex[eé]rcito)", re.I)
_NAO = re.compile(r"(osm|openstreetmap|google|microsoft|bing|overture|n[aã]o[ _]oficial)", re.I)
# atributos que se leem na imagem; os demais (nome, sigla, jurisdição...) precisam de fonte escrita
VISUAIS = {"tipo", "revestimento", "nr_faixas", "nr_pistas", "canteiro_divisorio", "tipo_elemento_viario", "posicao_pista_elemento_viario",
           "material_construcao_elemento_viario", "situacao_fisica", "trafego", "texto_edicao", "visivel", "ordem_simbologia",
           "limite_legal", "limite_especial", "em_litigio"}
OSM_REF = "OpenStreetMap (só consulta, não copiar)"

IBGE_FACES = ("https://geoftp.ibge.gov.br/recortes_para_fins_estatisticos/malha_de_setores_censitarios/censo_2022/"
              "base_de_faces_de_logradouros_versao_2022_censo_demografico/shp/{uf}_faces_de_logradouros_2022_shp.zip")
IBGE_WFS = "https://geoservicos.ibge.gov.br/geoserver/wfs"
# a mesma base em arquivo, para quando o servidor acima não responde
IBGE_ZIP = ("https://geoftp.ibge.gov.br/cartas_e_mapas/bases_cartograficas_continuas/bc250/versao2025/shapefiles/"
            "bc_250_shapefiles_2026_03_03.zip")
ESSENCIAIS = ("vias", "município", "faces")  # sem elas não há nome, classe nem conferência da rede
BC250 = {"vias": "rod_via_deslocamento_l", "trecho rodoviário": "rod_trecho_rodoviario_l", "dutos": "dut_trecho_duto_l", "pontes": "tra_ponte_l",
         "túneis": "tra_tunel_l", "viadutos": "tra_passagem_elevada_viaduto_l", "travessias": "tra_travessia_l",
         "hidrovias": "hdv_trecho_hidroviario_l", "pistas de pouso": "aer_pista_ponto_pouso_p", "ferrovia": "fer_trecho_ferroviario_l"}
UF = {11: "RO", 12: "AC", 13: "AM", 14: "RR", 15: "PA", 16: "AP", 17: "TO", 21: "MA", 22: "PI", 23: "CE", 24: "RN", 25: "PB", 26: "PE", 27: "AL",
      28: "SE", 29: "BA", 31: "MG", 32: "ES", 33: "RJ", 35: "SP", 41: "PR", 42: "SC", 43: "RS", 50: "MS", 51: "MT", 52: "GO", 53: "DF"}


PARE = ("PARE: o IBGE não respondeu nem pelo servidor nem pelo arquivo. Não trace só pela imagem. Avise o operador com o texto de 'faltam', "
        "libere o bloco (blocos falhou) e termine. Seguir sem o IBGE só com ordem dele: seguir_sem_fontes(motivo).")


def nivel(fonte):
    """Peso da fonte. None quando não dá para saber de que tipo ela é."""
    out = []
    for s in str(fonte or "").split("+"):
        s = s.strip()
        out.append(OPERADOR if s.lower() in ("operador", "informado") else IMAGEM if s.lower() == "imagem"
                   else NADA if s.lower() in ("", "padrao", "regra", "banco", "agente") or s.startswith("largura") else NAO_OFICIAL if _NAO.search(s)
                   else OFICIAL if _OFICIAIS.match(s) else CARTA if _CARTAS.match(s) else None)
    out = [x for x in out if x is not None]
    return max(out) if out else None


def fonte_invalida(fonte):
    if nivel(fonte) is None:
        return dict(erro=f'Fonte "{fonte}" sem classificação. Escreva "oficial: órgão e ano", "carta: nome e ano", "não oficial: qual", "operador" ou "imagem".')
    return None


def e_google(c):
    """Camada que mostra imagem do Google, direto ou por um arquivo de descrição (XML, VRT)."""
    s = c.source().lower()
    if "google" in s or re.search(r"\bkhms?\d*\b", s):
        return True
    arq = s.split("|")[0]
    if arq.endswith((".xml", ".vrt", ".wms", ".tms")) and os.path.exists(c.source().split("|")[0]):
        with open(c.source().split("|")[0], encoding="utf-8", errors="replace") as f:
            return "google" in f.read(200000).lower()
    return False


def e_osm(c):
    """Camada vetorial que veio do OpenStreetMap (baixada pelo agente, QuickOSM, Geofabrik, Overture...)."""
    nomes = {x.name().lower() for x in c.fields()}
    return bool(nomes & {"osm_id", "osm_type", "osm_way_id", "full_id", "@id"} or {"fclass", "oneway"} <= nomes
                or re.search(r"openstreetmap|geofabrik|overpass|\bosm\b|osm_", (c.name() + " " + c.source()).lower()))


class Fontes:
    """Parte da classe Via que cuida da imagem, da ordem das fontes e das consultas."""

    # ============================================================ imagem
    def _imagem(self):
        if not self.est["imagem"]:
            raise ValueError("Sem imagem: peça ao operador para abrir a imagem no QGIS (arquivo local ou WMS) e use definir(imagem=...).")
        c = self._camada(self.est["imagem"])
        if e_google(c) and not self.est.get("teste"):
            raise ValueError("Google Satellite é só para teste e exemplo. Na produção use a imagem local ou o WMS carregado no projeto.")
        return c

    def imagens(self):
        """Imagens abertas no projeto que podem ser usadas."""
        return [dict(nome=c.name(), id=c.id(), origem=c.dataProvider().name(), so_teste=e_google(c))
                for c in QgsProject.instance().mapLayers().values() if isinstance(c, QgsRasterLayer) and c.isValid()]

    # ================================================== ordem das fontes
    def _por_fonte(self, r, k, valor, fonte, feicao):
        """Decide se o valor novo entra. A fonte de menor peso não troca o valor da de maior; toda divergência fica anotada."""
        velho, fv = r["at"].get(k), r["fonte"].get(k, "padrao")
        n, m = nivel(fonte), nivel(fv) or 0
        if velho in (None, "", A.A_PREENCHER) or m == NADA or velho == valor or valor in (None, "") or n == NADA:
            return velho in (None, "", A.A_PREENCHER) or m == NADA or n >= m
        fica = n >= m
        d = dict(feicao=feicao, atributo=k, ficou=valor if fica else velho, fonte=fonte if fica else fv, saiu=velho if fica else valor,
                 outra=fv if fica else fonte)
        so_acento = isinstance(valor, str) and isinstance(velho, str) and A.sem_acento(valor) == A.sem_acento(velho)
        if fonte != fv and not so_acento and d not in self.est["divergencias"]:
            self.est["divergencias"].append(d)
        return fica

    # ============================================================== IBGE
    def baixar_ibge(self, folga=100):
        """Baixa do IBGE as faces de logradouros (Censo 2022, com nome de rua) e a base BC250 na área e abre no projeto."""
        g = self._area().buffer(folga, 4)
        g.transform(self._tr(self.est["crs"], "EPSG:4674"))
        b = g.boundingBox()
        out, falhas, cods = {}, {}, set()
        self._wfs_caiu = self._zip_caiu = None
        for nome, camada in list(BC250.items()) + [("município", "lml_municipio_a")]:
            try:
                d = self._comum(f"bc250_{camada}.geojson", lambda c: self._bc250(camada, c), b)
            except (RuntimeError, ValueError, OSError) as x:
                falhas[nome] = str(x)
                continue
            if nome == "município":
                cods = {str(int(float(v))) for f in d["features"] for k, v in f["properties"].items()
                        if v and re.search(r"geoc|cd_mun|codigo", k, re.I) and re.fullmatch(r"\d{7}(\.0)?", str(v))}
                continue
            if d["features"]:
                arq = self._arq(f"ibge_bc250_{camada}.geojson")
                with open(arq, "w", encoding="utf-8") as f:
                    json.dump(d, f, ensure_ascii=False)
                c = self._abre(arq, f"IBGE BC250 2025: {nome}")
                if nome == "ferrovia":                     # é de outra subfase: só avisa que a linha pode ser trilho
                    pass
                elif nome != "trecho rodoviário" or f"IBGE BC250 2025: vias" not in out:  # as duas trazem as mesmas vias: uma basta na completude
                    self._registra_fonte(c, "oficial: IBGE BC250 2025", 80.0, nome in ("vias", "trecho rodoviário"))
                out[c.name()] = c.featureCount()
        self.est["municipios"] = sorted(cods)
        if cods:
            n = self._faces(sorted(cods), b)
            out.update(n.pop("camadas"))
            falhas.update(n)
        elif "município" not in falhas:
            falhas["município"] = "nenhum município do IBGE na área: confira a área"
        self.est["fontes_faltam"] = {k: x for k, x in falhas.items() if k.split()[0] in ESSENCIAIS}
        self._guardar("baixar_ibge", camadas=out, falhas=falhas, **(dict(servidor_fora_do_ar=self._wfs_caiu) if self._wfs_caiu else {}))
        if self.est["fontes_faltam"]:
            return dict(erro=PARE, faltam=self.est["fontes_faltam"], camadas=out)
        return dict(camadas=out, **(dict(nao_vieram=falhas) if falhas else {}), proximo="escolher_metodo(): rural ou o modelo desenha")

    def _bc250(self, camada, b):
        """Uma camada da BC250 no retângulo: pelo servidor WFS ou, depois que ele falha uma vez, pelo arquivo do geoftp."""
        if self._wfs_caiu is None:
            u = (f"{IBGE_WFS}?service=WFS&version=1.1.0&request=GetFeature&typeName=CCAR:BC250_2025_{camada}&outputFormat=application/json"
                 f"&srsName=EPSG:4674&bbox={b.xMinimum():.6f},{b.yMinimum():.6f},{b.xMaximum():.6f},{b.yMaximum():.6f},EPSG:4674")
            try:
                t = self._busca(u, espera=25).decode("utf-8", "replace")
                if t.lstrip()[:1] == "{":
                    return json.loads(t)
                self._wfs_caiu = "o servidor respondeu: " + " ".join(re.sub(r"<[^>]*>", " ", t).split())[:200]
            except (RuntimeError, ValueError) as x:
                self._wfs_caiu = str(x)[:300]
        for k, v in (("GDAL_HTTP_TIMEOUT", "120"), ("GDAL_HTTP_MAX_RETRY", "2"), ("CPL_VSIL_CURL_CHUNK_SIZE", "2097152"), ("CPL_VSIL_CURL_CACHE_SIZE", "67108864")):
            gdal.SetConfigOption(k, v)
        mem = f"/vsimem/bc250_{os.getpid()}_{camada}.geojson"
        try:
            gdal.ErrorReset()
            if self._zip_caiu:
                raise RuntimeError(self._zip_caiu)
            de = gdal.OpenEx(f"/vsizip//vsicurl/{IBGE_ZIP}/{camada}.shp", gdal.OF_VECTOR)
            ds = de and gdal.VectorTranslate(mem, de, format="GeoJSON", spatFilter=[b.xMinimum(), b.yMinimum(), b.xMaximum(), b.yMaximum()])
            if ds is None:
                self._zip_caiu = gdal.GetLastErrorMsg() or "não abriu"
                raise RuntimeError(self._zip_caiu)
            de = ds = None
            f = gdal.VSIFOpenL(mem, "rb")
            try:
                d = json.loads(bytes(gdal.VSIFReadL(1, gdal.VSIStatL(mem).size, f)).decode("utf-8"))
            finally:
                gdal.VSIFCloseL(f)
            return d
        except RuntimeError as x:
            raise RuntimeError(f"servidor: {self._wfs_caiu}; arquivo do geoftp: {str(x)[:200]}")
        finally:
            for k in ("GDAL_HTTP_TIMEOUT", "CPL_VSIL_CURL_CHUNK_SIZE"):
                gdal.SetConfigOption(k, None)
            gdal.Unlink(mem)

    def seguir_sem_fontes(self, motivo):
        """Só com ordem do operador: libera o desenho e a gravação sem os dados do IBGE."""
        self.est["sem_fontes"] = motivo
        self._guardar("seguir_sem_fontes", motivo=motivo)
        return dict(ok=True)

    def _sem_fonte(self):
        return dict(erro=PARE, faltam=self.est["fontes_faltam"]) if self.est.get("fontes_faltam") and not self.est.get("sem_fontes") else None

    def _plano(self):
        """(pasta comum aos blocos, retângulo de todos eles em graus), se a tarefa é um bloco de "blocos criar"."""
        raiz = os.path.dirname(self.pasta)
        if not os.path.exists(os.path.join(raiz, "plano.json")):
            raiz = os.path.dirname(raiz)
        try:
            with open(os.path.join(raiz, "plano.json"), encoding="utf-8") as f:
                p = json.load(f)
        except OSError:
            return None
        t, b = self._tr(p["crs"], "EPSG:4674"), None
        for x in p["blocos"].values():
            r = t.transformBoundingBox(QgsGeometry.fromWkt(x["wkt"]).boundingBox())
            if b is None:
                b = r
            else:
                b.combineExtentWith(r)
        d = os.path.join(raiz, "fontes_ibge")
        os.makedirs(d, exist_ok=True)
        return d, b.buffered(0.002)

    @staticmethod
    def _uma_vez(arq, faz, limite=600):
        """Faz o arquivo comum se ninguém fez; se outro bloco está fazendo, espera."""
        trava, t = arq + ".trava", time.time()
        while not os.path.exists(arq):
            try:
                os.mkdir(trava)
            except OSError:
                if time.time() - t > limite:
                    raise RuntimeError(f"Outro bloco não terminou de baixar {os.path.basename(arq)}.")
                try:
                    if time.time() - os.path.getmtime(trava) > limite:
                        os.rmdir(trava)
                except OSError:
                    pass
                time.sleep(0.5)
                continue
            try:
                if not os.path.exists(arq):
                    faz(arq + ".parte")
                    os.replace(arq + ".parte", arq)
            finally:
                os.rmdir(trava)
        return arq

    def _comum(self, nome, baixa, b):
        """Em blocos, baixa uma vez para todos e devolve só o que toca este."""
        p = self._plano()
        if p is None:
            return baixa(b)

        def faz(arq):
            with open(arq, "w", encoding="utf-8") as f:
                json.dump(baixa(p[1]), f, ensure_ascii=False)
        with open(self._uma_vez(os.path.join(p[0], nome), faz), encoding="utf-8") as f:
            d = json.load(f)

        def pontos(x):
            if isinstance(x[0], (int, float)):
                yield x
            else:
                for y in x:
                    yield from pontos(y)

        def toca(f):
            q = list(pontos(f["geometry"]["coordinates"])) if f.get("geometry") and f["geometry"].get("coordinates") else []
            return q and min(x[0] for x in q) <= b.xMaximum() and max(x[0] for x in q) >= b.xMinimum() and min(x[1] for x in q) <= b.yMaximum() and max(x[1] for x in q) >= b.yMinimum()
        return dict(d, features=[f for f in d["features"] if toca(f)])

    def _faces_comuns(self, m, u):
        """Em blocos, guarda as faces do município, na área do plano, num arquivo só."""
        p = self._plano()
        if p is None:
            return None
        origem = f"/vsizip//vsicurl/{u}/{UF.get(int(m[:2]))}/{m}_faces_de_logradouros_2022.shp"

        def faz(arq):
            r = p[1]
            gdal.VectorTranslate(arq, origem, format="GPKG", layerName="faces", geometryType="PROMOTE_TO_MULTI", spatFilter=[r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum()])
            if not os.path.exists(arq):
                raise RuntimeError("não baixou")
        return self._uma_vez(os.path.join(p[0], f"faces_{m}.gpkg"), faz)

    def _faces(self, municipios, b):
        drv, saida = ogr.GetDriverByName("GeoJSON"), self._arq("ibge_faces.geojson")
        if os.path.exists(saida):
            os.remove(saida)
        ds, lay, falhas, total = None, None, {}, 0
        for k, v in (("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR"), ("GDAL_HTTP_TIMEOUT", "45")):
            gdal.SetConfigOption(k, v)
        for m in municipios:
            uf = UF.get(int(m[:2]))
            u = IBGE_FACES.format(uf=uf)
            try:
                o = ogr.Open(self._faces_comuns(m, u) or f"/vsizip//vsicurl/{u}/{uf}/{m}_faces_de_logradouros_2022.shp")
            except (RuntimeError, OSError):
                o = None
            if o is None:
                falhas[f"faces {m}"] = f"{u} (depois abra {m}_faces_de_logradouros_2022.shp no QGIS e chame ruas_das_faces(camada))"
                continue
            l = o.GetLayer()
            l.SetSpatialFilterRect(b.xMinimum(), b.yMinimum(), b.xMaximum(), b.yMaximum())
            if ds is None:
                ds = drv.CreateDataSource(saida)
                lay = ds.CreateLayer("faces", l.GetSpatialRef(), ogr.wkbLineString)
                for i in range(l.GetLayerDefn().GetFieldCount()):
                    lay.CreateField(l.GetLayerDefn().GetFieldDefn(i))
            for f in l:
                x = ogr.Feature(lay.GetLayerDefn())
                x.SetFrom(f)
                lay.CreateFeature(x)
                total += 1
            l = o = None
        lay = ds = None
        cam = {}
        if total:
            c = self._abre(saida, "IBGE faces de logradouros 2022")
            self._registra_fonte(c, "oficial: IBGE Faces de Logradouros 2022", 30.0)
            cam[c.name()] = total
        return dict(falhas, camadas=cam)

    def _abre(self, arq, nome):
        for c in QgsProject.instance().mapLayersByName(nome):
            QgsProject.instance().removeMapLayer(c.id())
        c = QgsVectorLayer(arq, nome, "ogr")
        QgsProject.instance().addMapLayer(c)
        return c

    def _registra_fonte(self, c, fonte, folga, vias=True):
        """vias=False: a camada é de duto, pista de pouso e demais transportes."""
        novo = dict(nome=c.name(), fonte=fonte, folga=folga, vias=vias)
        k = next((k for k, x in enumerate(self.est["referencias"]) if x["nome"] == c.name()), None)
        if k is None:
            self.est["referencias"].append(novo)
        else:
            self.est["referencias"][k] = novo

    def usar_referencia(self, camada, fonte, folga=40.0, vias=True):
        """Registra uma camada aberta (carta antiga, base estadual ou municipal) para a completude. folga: deslocamento esperado, em metros.

        vias=False quando a camada é de duto, hidrovia, pista de pouso ou outro transporte que não seja via.
        """
        c, erro = self._camada(camada), fonte_invalida(fonte)
        if erro:
            return erro
        self._registra_fonte(c, fonte, folga, vias)
        self._guardar("usar_referencia", camada=c.name(), fonte=fonte)
        return dict(camada=c.name(), feicoes=c.featureCount(), fonte=fonte)

    # =============================================== eixos a partir das faces
    def ruas_das_faces(self, camada="IBGE faces de logradouros 2022", fonte="oficial: IBGE Faces de Logradouros 2022"):
        """Monta a rede inicial com o eixo entre as duas faces de cada rua, com o nome oficial. Depois, ajuste à imagem.

        A face é o lado da quadra, não a rua: o eixo é o meio entre os dois lados. Rua curva ou com um lado só não sai
        daqui; ela volta em desenhar, para o agente traçar sobre a imagem.
        """
        c = self._camada(camada)
        if e_osm(c):
            return dict(erro="Camada do OpenStreetMap: serve só para consulta.")
        t, area = self._tr(c.crs(), self.est["crs"]), self._area().buffer(150, 4)
        por = collections.defaultdict(list)
        ret = QgsFeatureRequest().setFilterRect(self._tr(self.est["crs"], c.crs()).transformBoundingBox(area.boundingBox()))
        for f in c.getFeatures(ret):
            n = A.nome_proprio(A.com_acento(" ".join(str(f[k]) for k in ("NM_TIP_LOG", "NM_TIT_LOG", "NM_LOG") if f[k])))
            g = QgsGeometry(f.geometry())
            g.transform(t)
            for p in g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]:
                if len(p) > 1:
                    por[n].append([(q.x(), q.y()) for q in p])
        novas, desenhar = [], []
        for nome, faces in por.items():
            for grupo in _grupos(faces, 45.0):
                eixo, larg = _eixo_das_faces(grupo)
                if eixo is None or nome is None:
                    q = ponto_em(max(grupo, key=comprimento), 1)[0]
                    desenhar.append(dict(nome=nome, motivo=larg if nome else "sem nome na fonte", perto=(round(q[0]), round(q[1])), metros=round(sum(comprimento(p) for p in grupo))))
                    continue
                # passa um pouco da última quadra, para encontrar a rua transversal
                a, b = _estica(eixo, larg / 2 + 6)
                at = A.padrao(self.modelo, 5)
                fo = {k: "padrao" for k in at}
                at["nome"], fo["nome"], fo["tipo"] = nome, fonte, fonte
                e = self.rede.nova_aresta(self.rede.novo_no(a), self.rede.novo_no(b), eixo, at, fo, origem="oficial:faces", visto=False)
                novas.append(e)
        self._noda()
        self._apara(35.0)
        self._recorta(area)
        self.est["cortar"] = True
        self._funde_cruzamentos()
        self.rede.limpa_nos()
        self._guardar("ruas_das_faces", vias=len(self.rede.arestas), a_desenhar=len(desenhar))
        return dict(vias=len(self.rede.arestas), ruas=len(novas), desenhar=desenhar)

    def _noda(self, tol=0.3, exceto=()):
        """Põe nó em todo cruzamento, menos onde uma das vias é obra (passa em desnível)."""
        r = self.rede
        for a, b, q in r.cruzamentos_sem_no():
            if any(r.arestas[e]["at"].get("tipo_elemento_viario") not in (None, A.NAO_APLICA) for e in (a, b) if e in r.arestas):
                continue
            n = r.conecta(q, tol)
            if n is None:
                continue
            for e in list(r.arestas):
                x = r.arestas[e]
                if n in (x["a"], x["b"]) or projeta(r.nos[n], r.pts(e))[0] > tol:
                    continue
                m, _ = r.divide(e, r.nos[n])
                r.funde_nos(n, m)

    def _funde_cruzamentos(self, tol=9.0):
        """Três ruas que se cruzam quase no mesmo lugar formam triângulos de poucos metros: vira um nó só. As pontas soltas ficam."""
        r, mudou = self.rede, True
        while mudou:
            mudou, g = False, r.liga()
            for e in sorted(r.arestas, key=lambda e: comprimento(r.pts(e))):
                x = r.arestas[e]
                if comprimento(r.pts(e)) >= tol:
                    break
                if min(len(g[x["a"]]), len(g[x["b"]])) > 1:
                    del r.arestas[e]
                    r.funde_nos(x["a"], x["b"])
                    mudou = True
                    break

    def _apara(self, sobra):
        """Tira as sobras que passaram da rua transversal e liga as pontas que ficaram aquém."""
        r = self.rede
        for e in list(r.arestas):
            g, x = r.liga(), r.arestas.get(e)
            if x and comprimento(r.pts(e)) < sobra and sorted((len(g[x["a"]]), len(g[x["b"]])))[0] == 1 and max(len(g[x["a"]]), len(g[x["b"]])) > 2:
                del r.arestas[e]
        r.limpa_nos()
        for e in list(r.arestas):
            for k in "ab":
                x = r.arestas.get(e)
                if x is None or len(r.liga().get(x[k], [])) != 1:
                    continue
                n = x[k]
                p, ang = r.nos[n], r.pts(e)
                u = ang[1] if k == "a" else ang[-2]
                d = math.dist(p, u) or 1
                q = (p[0] + (p[0] - u[0]) / d * sobra, p[1] + (p[1] - u[1]) / d * sobra)
                raio = QgsGeometry.fromPolylineXY([QgsPointXY(*p), QgsPointXY(*q)])
                melhor = None
                for f in r.arestas:
                    if f == e:
                        continue
                    i = raio.intersection(QgsGeometry.fromPolylineXY([QgsPointXY(*z) for z in r.pts(f)]))
                    if not i.isEmpty():
                        z = i.pointOnSurface().asPoint()
                        dd = math.dist(p, (z.x(), z.y()))
                        if melhor is None or dd < melhor[0]:
                            melhor = (dd, f, (z.x(), z.y()))
                if melhor:
                    m, _ = r.divide(melhor[1], melhor[2])
                    r.nos[n] = r.nos[m]
                    r.funde_nos(m, n)
        r.limpa_nos()

    # ================================================ atributos por posição
    def atributos_da_fonte(self, camada, fonte, campos, distancia=30.0, ids=None, minimo=0.7):
        """Passa atributos de uma camada de linhas (oficial ou carta antiga) para as vias que correm junto dela. A geometria não é usada.

        campos: {"atributo": "campo"}, {"atributo": ("campo", {"valor na fonte": valor na EDGV})} ou, para nome repartido,
        {"nome": ["NM_TIP_LOG", "NM_TIT_LOG", "NM_LOG"]}, como nas faces do IBGE. A ordem das fontes é respeitada:
        o que entra, o que não entra e a divergência vão para o relatório.
        """
        c, erro = self._camada(camada), fonte_invalida(fonte)
        if erro:
            return erro
        if e_osm(c):
            return dict(erro="OpenStreetMap só serve para consulta: use osm_perto() e atribuir() via por via.")
        falta = [x for v in campos.values() for x in (v if isinstance(v, list) else [v[0]] if isinstance(v, tuple) else [v])]
        falta = [x for x in falta if x not in c.fields().names()]
        if falta:
            return dict(erro=f"Campos que a camada não tem: {falta}", campos=c.fields().names())
        t, linhas = self._tr(c.crs(), self.est["crs"]), []
        caixa = self._area().boundingBox().buffered(distancia)
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if g.boundingBox().intersects(caixa):
                linhas.append((g, f))
        feitas, mantidos = collections.Counter(), 0
        for e in list(ids or self.rede.arestas):
            p = self.rede.pts(e)
            L, voto = comprimento(p), collections.Counter()
            n = 9
            for k in range(n):
                q, ang = ponto_em(p, L * (k + .5) / n)
                pt, m = QgsPointXY(*q), None
                for i, (g, _) in enumerate(linhas):
                    d2 = g.closestSegmentWithContext(pt)[0]
                    if d2 < 0 or d2 > distancia ** 2 or (m and d2 >= m[0]):
                        continue
                    a2 = math.pi / 2 - g.interpolateAngle(g.lineLocatePoint(QgsGeometry.fromPointXY(pt)))
                    if abs(math.cos(ang - a2)) > 0.9:
                        m = (d2, i)
                if m:
                    f = linhas[m[1]][1]
                    voto[tuple(self._valor_fonte(f, v, k) for k, v in campos.items())] += 1
            if not voto or voto.most_common(1)[0][1] < minimo * n:
                continue
            novos = {k: x for k, x in zip(campos, voto.most_common(1)[0][0]) if x is not None}
            antes = len(self.est["divergencias"])
            erro = self._atribui(e, novos, fonte)
            if erro:
                return erro
            mantidos += len(self.est["divergencias"]) - antes
            feitas.update(list(novos))
        self._guardar("atributos_da_fonte", camada=c.name(), fonte=fonte, vias=dict(feitas.most_common()))
        return dict(linhas=len(linhas), atributos=sorted(campos), vias_por_atributo={k: feitas[k] for k in campos if k in feitas}, divergencias=mantidos)

    @staticmethod
    def _valor_fonte(f, v, k):
        x = " ".join(str(f[c]) for c in v if f[c]) if isinstance(v, list) else f[v[0]] if isinstance(v, tuple) else f[v]
        x = None if x is None or str(x) in ("", "NULL") else x
        if x is not None and isinstance(v, tuple):
            x = v[1].get(x, v[1].get(str(x)))
        if x is not None and k in ("nome", "nome_elemento_viario"):
            x = A.nome_proprio(A.com_acento(x))
        return str(x) if x is not None and k in ("nr_faixas", "nr_pistas") else x

    # ======================================================= OpenStreetMap
    def consultar_osm(self, folga=200, mostrar=True):
        """Baixa as vias do OpenStreetMap para consulta. Nada dele entra na rede: o agente desenha sobre a imagem.
        mostrar=False não abre a camada (é assim que varrer() consulta)."""
        g = self._area().buffer(folga, 4)
        g.transform(self._tr(self.est["crs"], "EPSG:4326"))
        b = g.boundingBox()
        cx = f"{b.yMinimum():.6f},{b.xMinimum():.6f},{b.yMaximum():.6f},{b.xMaximum():.6f}"
        q = f'[out:json][timeout:90];way["highway"]({cx});(._;>;);out body;'
        d, origem = self._osm(b"data=" + bytes(QUrl.toPercentEncoding(q)), b, "highway")
        with open(self._arq("osm.json"), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        r = dict(servidor=origem, camada=OSM_REF, **self._mostra_osm(d)) if mostrar else dict(servidor=origem, vias_osm=sum(e["type"] == "way" for e in d["elements"]))
        self._guardar("consultar_osm", vias=r["vias_osm"])
        return r

    def _osm_linhas(self):
        """(id, etiquetas, pontos em UTM) do arquivo de consulta."""
        if not os.path.exists(self._arq("osm.json")):
            return []
        with open(self._arq("osm.json"), encoding="utf-8") as f:
            d = json.load(f)
        t = self._tr("EPSG:4326", self.est["crs"])
        pos = {}
        for e in d["elements"]:
            if e["type"] == "node":
                p = t.transform(QgsPointXY(e["lon"], e["lat"]))
                pos[e["id"]] = (p.x(), p.y())
        out = []
        for w in d["elements"]:
            if w["type"] == "way" and w.get("tags", {}).get("highway"):
                p = [pos[n] for n in w["nodes"] if n in pos]
                if len(p) > 1:
                    out.append((str(w["id"]), w["tags"], p))
        return out

    def osm_perto(self, onde, vista=None, raio=20.0):
        """O que o OpenStreetMap diz de uma via (id) ou de um ponto. Só para tirar dúvida; se usar, atribuir(..., fonte="não oficial: OpenStreetMap")."""
        if isinstance(onde, int):
            p = self.rede.pts(onde)
            pts = [ponto_em(p, comprimento(p) * k / 4)[0] for k in (1, 2, 3)]
        else:
            pts = [self._coord(onde, vista)]
        out = []
        for w, tg, l in self._osm_linhas():
            d = max(projeta(q, l)[0] for q in pts)
            if d <= raio:
                out.append((round(d, 1), dict(osm=w, distancia_m=round(d, 1), **{k: tg[k] for k in (
                    "highway", "name", "ref", "surface", "lanes", "oneway", "bridge", "tunnel", "bridge:name", "operator") if k in tg})))
        return [x for _, x in sorted(out, key=lambda x: x[0])]

    def _copias_osm(self):
        """(feição, ponto) das que têm os vértices do OpenStreetMap: geometria copiada, que não pode ser entregue."""
        malha = collections.defaultdict(list)
        linhas = [l for _, _, l in self._osm_linhas()]
        if os.path.exists(self._arq("osm_transportes.json")):
            linhas += [l for _, _, geom, l in self._itens_osm() if geom != "p"]
        for l in linhas:
            for q in l:
                malha[(int(q[0]), int(q[1]))].append(q)
        if not malha:
            return []

        def igual(p, tol):
            return any(math.dist(p, q) <= tol for i in (-1, 0, 1) for j in (-1, 0, 1) for q in malha.get((int(p[0]) + i, int(p[1]) + j), ()))
        out = []
        todas = [(e, self.rede.pts(e)) for e in self.rede.arestas]
        todas += [(f"T{i}", r["pts"]) for i, r in self.tr.items() if r["camada"][-1] != "p"]
        for e, p in todas:
            tol = 0.3 if len(p) > 3 else 0.1
            if sum(igual(q, tol) for q in p) >= max(2, math.ceil(0.7 * len(p))):
                out.append((e, p[0]))
        return out

    def _referencias(self, vias=True):
        """Linhas de cada fonte que cobre a área: (prefixo, fonte, folga, [(id, nome, geometria em UTM, etiquetas do OSM ou None)])."""
        area, out = self._area(), []
        for k, x in enumerate(self.est["referencias"], 1):
            c = next(iter(QgsProject.instance().mapLayersByName(x["nome"])), None)
            if c is None or x.get("vias", True) != vias:
                continue
            t, l = self._tr(c.crs(), self.est["crs"]), []
            campo = next((f.name() for f in c.fields() if f.name().lower() in ("nome", "nm_log", "name", "nm_nome")), None)
            ret = QgsFeatureRequest().setFilterRect(self._tr(self.est["crs"], c.crs()).transformBoundingBox(area.boundingBox()))
            for f in c.getFeatures(ret):
                g = QgsGeometry(f.geometry())
                g.transform(t)
                if g.intersects(area):
                    n = str(f[campo]) if campo and f[campo] else None
                    l.append((f"r{k}:{f.id()}", None if n == "NULL" else n, g.intersection(area), None))
            out.append((f"r{k}", x["fonte"], x["folga"], l))
        return out

    def _referencias_fechadas(self):
        """Fontes registradas cuja camada saiu do projeto: sem elas a completude pareceria melhor do que é."""
        return [x["nome"] for x in self.est["referencias"] if not QgsProject.instance().mapLayersByName(x["nome"])]

    def dispensar(self, ids, motivo):
        """Diz por que uma via de referência listada em completude() não entrou. ids como vêm de lá ("osm:123", "r1:7")."""
        for i in [ids] if isinstance(ids, str) else ids:
            self.est["dispensadas"][i] = motivo
        self._guardar("dispensar", ids=ids, motivo=motivo)
        return dict(dispensadas=len(self.est["dispensadas"]))


# ==================================================================== contas
def _grupos(faces, dist):
    """Junta as faces da mesma rua que estão a até dist uma da outra."""
    gs = [QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in f]) for f in faces]
    pai = list(range(len(faces)))

    def raiz(i):
        while pai[i] != i:
            pai[i] = pai[pai[i]]
            i = pai[i]
        return i
    for i in range(len(gs)):
        for j in range(i):
            if raiz(i) != raiz(j) and gs[i].boundingBox().buffered(dist).intersects(gs[j].boundingBox()) and gs[i].distance(gs[j]) <= dist:
                pai[raiz(i)] = raiz(j)
    out = collections.defaultdict(list)
    for i, f in enumerate(faces):
        out[raiz(i)].append(f)
    return list(out.values())


def _eixo_das_faces(faces):
    """(eixo, largura entre as faces), ou (None, motivo) quando a rua é curva ou só tem um lado."""
    P, U = [], []
    for f in faces:
        L = comprimento(f)
        for k in range(max(2, int(L / 4)) + 1):
            q, a = ponto_em(f, L * k / max(2, int(L / 4)))
            P.append(q)
            U.append((math.cos(2 * a), math.sin(2 * a)))
    P, U = np.array(P), np.array(U)
    m = U.mean(0)
    ang = math.atan2(m[1], m[0]) / 2
    u, n, c = np.array([math.cos(ang), math.sin(ang)]), np.array([-math.sin(ang), math.cos(ang)]), P.mean(0)
    retos = (U @ np.array([math.cos(2 * ang), math.sin(2 * ang)])) > math.cos(2 * math.radians(22))
    if retos.mean() < 0.85:
        return None, "rua curva"
    s, d = (P - c)[retos] @ u, (P - c)[retos] @ n
    q = np.floor(s / 12).astype(int)
    med = []
    for k in range(q.min(), q.max() + 1):
        x = d[q == k]
        if len(x) and 5 <= x.max() - x.min() <= 70:
            med.append((k * 12 + 6, (x.max() + x.min()) / 2, x.max() - x.min()))
    if len(med) < 2:
        return None, "só um lado da rua na fonte"
    M = np.array(med)
    larg = float(np.median(M[:, 2]))
    M = M[np.abs(M[:, 2] - larg) < 0.35 * larg]
    if len(M) < 2:
        return None, "largura irregular"
    st = np.arange(s.min(), s.max() + 6, 12.0)
    mid = np.interp(st, M[:, 0], M[:, 1])
    j = min(5, len(mid) | 1 if len(mid) % 2 else max(1, len(mid) - 1))
    mid = np.convolve(np.pad(mid, j // 2, mode="edge"), np.ones(j) / j, "valid")
    pts = [tuple(c + u * a + n * b) for a, b in zip(st, mid)]
    return simplifica([(float(x), float(y)) for x, y in pts], 1.5), larg


def _estica(p, d):
    def f(a, b):
        L = math.dist(a, b) or 1
        return (a[0] + (a[0] - b[0]) / L * d, a[1] + (a[1] - b[1]) / L * d)
    return f(p[0], p[1]), f(p[-1], p[-2])
