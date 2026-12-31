# -*- coding: utf-8 -*-
"""Operações que o agente chama no QGIS. Toda função devolve um dicionário curto."""
import collections
import datetime
import json
import math
import os
import re
import uuid

from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsEditorWidgetSetup, QgsFeature, QgsFeatureRequest, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes, NULL
from qgis.PyQt.QtCore import QMetaType

from .base import GEO, leia, limpo
from .comum import BARRAGENS, BUEIRO, CLASSES, ELE, FER, HID, NIV, NIVEL, NOMES, PONTES, TIPO, VAUS, VIA, Comum, dec, familia, grande, inteiro, r1
from .geometria import comprimento, corta, emenda, indice, linha, onde, ponto, ponto_em
from .malha import Malha, numero
from .contrato import Contrato

FARELO = 5.0  # m²: laço, bico ou sobra de polígono menor que isso não aparece em 1:25.000
INVALIDAS, REPETIDAS = "dsgtools:identifyandfixinvalidgeometries", "dsgtools:identifyduplicatedgeometries"
VERTICES, BORDAS = "dsgtools:identifyunsharedvertexonintersectionsalgorithm", "dsgtools:identifyunsharedvertexonsharededgesalgorithm"  # vértice não compartilhado: onde as linhas se cruzam e onde correm juntas

# valor inicial do que só serve à edição da carta
INICIAL = dict(situacao_fisica=3, visivel=1, justificativa_txt=2, config_comprimento_simb=2, exibir_lado_simbologia=1, exibir_ponta_simbologia=1)
VAZIO_VIA = dict(tipo_elemento_viario=97, nome_elemento_viario=None, posicao_pista_elemento_viario=97, material_construcao_elemento_viario=97, posicao_relativa=2)


class Intersecao(Contrato, Comum):
    """Uma tarefa: uma área, uma imagem e um banco. O estado fica na pasta de trabalho.

    Códigos: X é cruzamento achado pelo programa; O é obra (ponte, vau, bueiro, túnel ou passagem em nível); F é obra dada por uma fonte (DNIT, carta antiga...).
    """
    TRAVA = ("erros", "fontes_nao_consultadas")

    def _onde(self, k):
        d, n = self.est["cz" if str(k)[:1] in "Xx" else "ob"], re.sub(r"\D", "", str(k))
        return n in d and (self._meio_de(d[n]["linha"]) if "linha" in d[n] else d[n]["p"]) or None

    def _camadas_gravadas(self):
        return [self._id_camada(n) for n in (ELE, NIV, VIA, FER, HID)]

    TRABALHO = ("ob", "prox", "cz", "fontes", "justificados", "fora", "apaga")

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = leia("parametros.json"), leia("modelo_intersecao.json")
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, camadas={}, modelo="2.0", vistas={}, registro=[], ob={}, prox=1, cz={}, fontes={}, fontes_lidas=[], classes={}, consultas_osm=[], imagem_teste=None, dsgtools=None, justificados=[], fora=[], apaga=[], inicio=None)
        if os.path.exists(self._arq(self.ESTADO)):
            with open(self._arq(self.ESTADO), encoding="utf-8") as f:
                self.est.update(json.load(f))
            self.escala = escala or self.est.get("escala", self.escala)
            if any("ordem" not in f for f in self.est["fontes"].values()):  # pasta da versão 0.1.0: as fontes não tinham prioridade e vinham do OpenStreetMap
                self.est.update(fontes={}, fontes_lidas=[])

    # ============================================================== estado
    def _guardar(self, acao=None, **dados):
        if acao:
            self._registra(acao, dados)
        self._grava_estado()
        self._mostra()

    def _antes(self):
        """Guarda o trabalho para desfazer(). Chame antes de mudar."""
        d = self._arq("desfazer")
        os.makedirs(d, exist_ok=True)
        fila = sorted(x for x in os.listdir(d) if x.endswith(".json"))
        for v in fila[:-19]:
            os.remove(os.path.join(d, v))
        n = f"{int(fila[-1][:6]) + 1 if fila else 1:06d}.json"
        with open(os.path.join(d, n), "w", encoding="utf-8") as f:
            json.dump({k: self.est[k] for k in self.TRABALHO}, f, ensure_ascii=False)

    def desfazer(self):
        """Volta um passo de decisão. Não desfaz gravar(): para isso use o desfazer do QGIS, camada por camada, antes de salvar."""
        d = self._arq("desfazer")
        fila = sorted(x for x in os.listdir(d) if x.endswith(".json")) if os.path.isdir(d) else []
        if not fila:
            return dict(erro="Nada para desfazer.")
        a = os.path.join(d, fila[-1])
        with open(a, encoding="utf-8") as f:
            self.est.update(json.load(f))
        os.remove(a)
        self._guardar("desfazer")
        return dict(obras=len(self.est["ob"]), por_decidir=len(self._abertos()), restam=len(fila) - 1)

    def tipos(self):
        """Códigos usados nesta subfase, com o nome da EDGV Topo. 0 é a passagem em nível, que a EDGV Topo não tem."""
        d = next(a for a in self._atributos(VIA) if a["nome"] == "tipo_elemento_viario")["valores"]
        return {k: d.get(str(k), n) for k, n in NOMES.items() if str(k) in d or k in (BUEIRO, NIVEL)}

    # ============================================================= preparo
    def definir(self, imagem=None, area=None, camadas=None, teste=False):
        """Diz com que imagem, área e camadas trabalhar.

        imagem: nome ou id de uma ortoimagem local ou de um WMS já aberto no projeto. teste=True: só quando o operador disser que é teste; aceita o Google Satellite, e o relatório registra. area: [xmin, ymin, xmax, ymax] em graus, camada de moldura (usa a seleção) ou "tela".
        camadas: só se o nome no projeto não for o da EDGV ou se houver duas com o mesmo nome. Exemplo: {"via": "minhas_vias", "ferrovia": ..., "drenagem": ..., "agua": ..., "elemento": ...}.
        """
        if imagem:
            r = self._define_imagem(imagem, teste)
            if r:
                return r
        if area is not None:
            velha = self.est["area"]
            if not self._le_area(area):
                return dict(erro="Área vazia.")
            if velha and velha != self.est["area"] and self.est["ob"]:
                self.est["area"], self._a = velha, None
                return dict(erro="Esta pasta já tem trabalho de outra área: use outra pasta.")
        for n, ref in (camadas or {}).items():
            if n not in self.par["camadas"] or n == "_leia":
                return dict(erro=f"Classe desconhecida: {n}.", classes=[k for k in self.par["camadas"] if k != "_leia"])
            self.est["camadas"][self.par["camadas"][n]] = self._camada(ref).id()
        for n in (self.par["camadas"][k] for k in ("via", "ferrovia", "drenagem", "agua", "elemento", "nivel")):  # fixa a camada, para não trocar se outra de mesmo nome abrir depois
            c = self._id_camada(n)
            if c is not None:
                self.est["camadas"][n] = c.id()
        c = self._id_camada(ELE) or self._id_camada(VIA)
        if c is not None:
            self.est["modelo"] = "2.0" if "geocodigo" in c.fields().names() else "1.4"
        self.L = None
        self.est["inicio"] = self.est["inicio"] or datetime.datetime.now().isoformat(timespec="seconds")
        self._guardar("definir", imagem=imagem, camadas=camadas)
        return self.situacao()

    def criar_camadas(self, caminho=None):
        """Cria as camadas que faltam: infra_elemento_viario_l, aux_passagem_nivel_p e aux_revisao. Sem caminho, no mesmo GeoPackage das vias; num banco do servidor, só as que ele já tem servem."""
        ref = self._id_camada(VIA) or self._id_camada(HID)
        if not caminho:
            if ref is None or ref.providerType() != "ogr":
                return dict(erro="As vias não estão em GeoPackage: dê o caminho de um .gpkg para as camadas novas.")
            caminho = ref.source().split("|")[0]
        txt = "varchar(255)"
        ident = [("id", txt)] + ([("geocodigo", txt)] if self.est["modelo"] == "2.0" else [])
        W = dict(p=QgsWkbTypes.Type.MultiPoint, l=QgsWkbTypes.Type.MultiLineString, a=QgsWkbTypes.Type.MultiPolygon)
        planos = [(ELE, W["l"], ident + [(a["nome"], a["tipo"]) for a in self._atributos(ELE)] + [("observacao", txt)]), (NIV, W["p"], [("id", txt), ("nome", txt), ("observacao", txt)])]
        planos += [(f"aux_revisao_{s}", W[s], ident + [("descricao", txt), ("subfase_id", "integer"), ("corrigido", "smallint"), ("justificativa", txt), ("observacao", txt)]) for s in "pla"]
        feitas = []
        for nome, geom, cs in planos:
            if self._id_camada(nome) is not None:
                continue
            u = f"{caminho}|layername={nome}"
            if not (os.path.exists(caminho) and QgsVectorLayer(u, nome, "ogr").isValid()):
                fs = QgsFields()
                for n, t in cs:
                    c = QgsField(n, TIPO[t.split("(")[0]])
                    if t.startswith("varchar"):
                        c.setLength(255)
                    fs.append(c)
                o = QgsVectorFileWriter.SaveVectorOptions()
                o.driverName, o.layerName, o.fileEncoding, o.layerOptions = "GPKG", nome, "UTF-8", ["GEOMETRY_NAME=geom", "FID=fid"]
                if os.path.exists(caminho):
                    o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
                w = QgsVectorFileWriter.create(caminho, fs, geom, QgsCoordinateReferenceSystem(GEO), QgsProject.instance().transformContext(), o)
                if w.hasError() != QgsVectorFileWriter.WriterError.NoError:
                    raise RuntimeError(w.errorMessage())
                del w
                feitas.append(nome)
            c = QgsVectorLayer(u, nome, "ogr")
            if nome == ELE:
                for a in self._atributos(ELE):
                    if a.get("valores"):
                        c.setEditorWidgetSetup(c.fields().indexOf(a["nome"]), QgsEditorWidgetSetup("ValueMap", {"map": [{f"{n} ({k})": k} for k, n in a["valores"].items()]}))
                if nome in feitas:
                    c.saveStyleToDatabase("dominios", "Nomes dos domínios da EDGV Topo na tabela", True, "")
            QgsProject.instance().addMapLayer(c)
            self.est["camadas"][nome] = c.id()
        self._guardar("criar_camadas", caminho=caminho, novas=feitas)
        return dict(caminho=caminho, criadas=feitas, abertas=[p[0] for p in planos])

    def situacao(self):
        """Onde a tarefa está e o que falta."""
        d = dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, sistema=self.est["crs"], imagem=self._texto_imagem(), camadas={k: bool(v) for k, v in self.prerequisitos().items() if k != "faltam"})
        if self.est["area"]:
            c = collections.Counter(self._classe_cz(x) for x in self.est["cz"].values())
            d.update(cruzamentos=len(self.est["cz"]), por_classe=dict(c), por_decidir=len(self._abertos()), por_ver=len(self._por_ver()), obras=dict(collections.Counter(NOMES[o["tipo"]] for o in self.est["ob"].values())),
                     fontes_lidas=self.est["fontes_lidas"], fontes_por_resolver=len(self._fontes_abertas()))
            f = self.prerequisitos()["faltam"]
            if f:
                d["aviso"] = f"Não estão abertas: {', '.join(f)}. A interseção vem depois da hidrografia, das vias e da ferrovia no fluxo da DSG; sem elas faltam cruzamentos. Se não há ferrovia ou massa d'água na área, siga e diga isso no relatório."
        return d

    # ========================================================= cruzamentos
    @staticmethod
    def _classe_cz(x):
        return "via x ferrovia" if x["t"] == "N" else ("ferrovia" if x["m"] == "F" else "via") + " x água"

    def _prepara(self, reler=False):
        """Lê o banco e casa com o trabalho: os cruzamentos pela posição e as obras pela geometria, porque os códigos das feições mudam quando a linha é dividida ou salva."""
        if self.L is not None and not reler:
            return
        self._ler()
        velhos, novos, usados = self.est["cz"], {}, set()
        prox = max(map(int, velhos), default=0) + 1
        achados = sorted(self._acha_cruzamentos(), key=lambda x: (x["t"], x["m"] == "F", -round(x["p"][1] / 200), x["p"][0]))
        for x in achados:
            c = [(math.dist(x["p"], y["p"]), k) for k, y in velhos.items() if k not in usados and y["t"] == x["t"] and y["m"] == x["m"] and math.dist(x["p"], y["p"]) < 5]
            if c:
                k = min(c)[1]
                usados.add(k)
                novos[k] = dict(velhos[k], **x)
            else:
                novos[str(prox)] = dict(x, med=None, visto=False, fora=None)
                prox += 1
        self.est["cz"] = dict(sorted(novos.items(), key=lambda z: int(z[0])))
        banco, tirar = self._obras_do_banco(), list(self.est["apaga"])
        for o in [o for o in self.est["ob"].values() if o["db"]] + tirar:
            g = o["gravada"]
            b = next((b for b in banco if b["tipo"] == g["tipo"] and self._mesma(b["linha"], g["linha"])), None)
            if b:
                o["db"] = b["db"]
                banco.remove(b)
            elif o in tirar:
                self.est["apaga"].remove(o)
            else:
                o["db"], o["mudou"] = None, "geo"
        for b in banco:
            self._cria(b["tipo"], b["m"], b["linha"], [], dict(b["at"]), {}, "banco", b["db"])

    def _mesma(self, p, q):
        if len(p) == 1 or len(q) == 1:
            return len(p) == len(q) and math.dist(p[0], q[0]) < .5
        return self._comum(p, q) > .5 and self._comum(q, p) > .5

    def _cria(self, tipo, m, pts, xs, at, de, origem, db=None):
        k = str(self.est["prox"])
        self.est["prox"] += 1
        pts = [list(p) for p in pts]
        self.est["ob"][k] = dict(tipo=tipo, m=m, linha=pts, x=xs, at=at, de=de, origem=origem, db=db, mudou=False if db else "geo", gravada=dict(tipo=tipo, linha=pts) if db else None)
        return k

    def _resolve(self, x, k):
        """O que resolve o cruzamento: códigos das obras, "outra 302" (de outra subfase), "fora" (decidido que não tem) ou nada."""
        l = [f"O{i}" for i, o in self.est["ob"].items() if k in o["x"] or self._cobre(o, x)]
        if l:
            return l
        e = self._de_outra_subfase(x)
        return [f"outra {e}"] if e else ["fora"] if x["fora"] else []

    def _abertos(self):
        self._prepara()
        return [k for k, x in self.est["cz"].items() if not self._resolve(x, k)]

    def _por_ver(self):
        self._prepara()
        return [k for k, x in self.est["cz"].items() if not x["visto"]]

    def cruzamentos(self, medir=True):
        """Acha todos os lugares em que via ou ferrovia passa pela água e em que via cruza ferrovia, e mede a imagem em cada um. Rode de novo se as linhas mudarem: as decisões ficam."""
        falta = [n for n in ("via", "drenagem") if n in self.prerequisitos()["faltam"]]
        if falta or not self.est["area"]:
            return dict(erro="Defina a área e abra vias e drenagem antes." if not self.est["area"] else f"Falta abrir: {', '.join(falta)}.")
        if medir and not self.est["imagem"]:
            return dict(erro="Falta a imagem. Peça ao operador uma ortoimagem em arquivo local ou um WMS aberto no projeto e chame definir(imagem=...).")
        self._antes()
        self._prepara(True)
        for x in self.est["cz"].values():
            if medir and x["t"] == "A" and not x["med"]:
                x["med"] = self._mede(x)
        self._guardar("cruzamentos", total=len(self.est["cz"]))
        ab = self._abertos()
        sug = collections.Counter(NOMES.get((self.est["cz"][k]["med"] or {}).get("sugere"), "sem sugestão") if self.est["cz"][k]["t"] == "A" else "passagem em nível, a conferir" for k in ab)
        return dict(total=len(self.est["cz"]), por_classe=dict(collections.Counter(self._classe_cz(x) for x in self.est["cz"].values())), por_decidir=len(ab), sugestoes=dict(sug),
                    com_aviso={f"X{k}": x["aviso"] for k, x in self.est["cz"].items() if x["aviso"]}, veja="ver_cruzamentos(pagina=1); a sugestão é só indício, quem decide é você olhando")

    def _vizinhos(self, k):
        """Outros cruzamentos da mesma drenagem a menos de 30 m: pista dupla, ou via ao lado da ferrovia, sobre o mesmo bueiro."""
        x = self.est["cz"][k]
        return [j for j, y in self.est["cz"].items() if j != k and y["t"] == "A" and set(y["hs"]) & set(x["hs"]) and math.dist(x["p"], y["p"]) < 30]

    def lista(self, ids=None):
        """Um dicionário por cruzamento: o que cruza, a medida, a sugestão, o aviso, as fontes perto e o que já foi decidido."""
        self._prepara()
        out = []
        for k in (self._numeros(ids) if ids else self.est["cz"]):
            x = self.est["cz"].get(k)
            if not x:
                continue
            m = x["med"] or {}
            out.append({a: b for a, b in dict(id=f"X{k}", quem=self._quem(x), centro=r1(x["p"]), agua_m=round(comprimento(x["agua"])) if x["agua"] else None, sugere=NOMES.get(m.get("sugere")), porque=m.get("porque"), aviso=x["aviso"],
                                              vizinhos=[f"X{j}" for j in self._vizinhos(k)], fontes=[f"F{i} {NOMES[f['tipo']]} ({f['fonte']})" for i, f in self.est["fontes"].items() if self._fonte_em(f, x)],
                                              decidido=self._resolve(x, k), motivo=x["fora"], visto=x["visto"]).items() if b not in (None, [], "")})
        return out

    @staticmethod
    def _numeros(ids):
        """Aceita 4, "4", "X4" ou uma lista deles, e "X10-X25" para uma faixa."""
        out = []
        for i in [ids] if isinstance(ids, (int, str)) else ids or []:
            p = [x.strip().lstrip("XxOoFf") for x in str(i).split("-")]
            out += [str(k) for k in range(int(p[0]), int(p[-1]) + 1)] if len(p) == 2 else [str(int(p[0]))]
        return out

    def _pega(self, ids, de="cz"):
        self._prepara()
        ns = self._numeros(ids)
        ruim = [k for k in ns if k not in self.est[de]]
        return ns, dict(erro=f"Não existe: {', '.join(('X' if de == 'cz' else 'O') + k for k in ruim)}.") if ruim or not ns else None

    # ============================================================= decisão
    def _extremos(self, extremos, vista, eixo):
        """Os dois extremos dados pela IA, levados à linha: (s0, s1) ou erro."""
        ps = [self._coord(q, vista) for q in extremos]
        if len(ps) != 2:
            return dict(erro="Dê dois pontos: o começo e o fim da obra.")
        l = [onde(eixo, q) for q in ps]
        if max(d for _, d in l) > 20:
            return dict(erro=f"Um dos extremos está a {max(d for _, d in l):.0f} m da linha. Confira os pontos ou a vista; se a linha é que está fora do lugar, ela se corrige na subfase dela.")
        a, b = sorted(s for s, _ in l)
        return (a, b) if b - a >= 1 else dict(erro="Os dois extremos caem no mesmo ponto da linha.")

    def _atributos_iniciais(self, tipo, m, ks):
        """Material, pistas e faixas que a própria via e o tipo já determinam."""
        vs = [self.L[k[0]][k]["at"] for k in ks if k[0] in "RF" and k in self.L[k[0]]]
        pistas, faixas = (max([inteiro(v.get(n)) or 0 for v in vs] or [0]) for n in ("nr_pistas", "nr_faixas"))
        at = dict(nome=None, material=97 if tipo in VAUS + BARRAGENS else 0, situacao_fisica=3, posicao_pista=97, nr_pistas="0", nr_faixas="0")
        if m == "R" and tipo not in (BUEIRO, NIVEL):
            at.update(nr_pistas=str(max(pistas, 1)), nr_faixas=str(max(faixas, 1)), posicao_pista=12 if pistas > 1 else 97)
        return at

    def _fontes_da_obra(self, tipo, xs, pts):
        """Fontes da mesma família em cima da obra, da mais para a menos prioritária e, na mesma classe, da mais perto para a mais longe."""
        g = linha(pts) if len(pts) > 1 else ponto(pts[0])
        l = []
        for f in self.est["fontes"].values():
            h = linha(f["linha"]) if len(f["linha"]) > 1 else ponto(f["p"])
            if familia(f["tipo"]) == familia(tipo) and not f["sit"] and (any(self._fonte_em(f, self.est["cz"][k]) for k in xs) or not xs and h.distance(g) < self._v("fonte_perto_m")):
                l.append((f["ordem"], h.distance(g), f))
        return [f for _, _, f in sorted(l, key=lambda z: z[:2])]

    def _usa_fontes(self, o):
        """Nome e material das fontes: oficial, depois carta antiga, depois não oficial. O que já veio de fonte de classe pior é trocado; o que foi visto na imagem ou já estava no banco fica, e validar() mostra o desacordo."""
        at, de, xs = o["at"], o["de"], [k for k in o["x"] if k in self.est["cz"]]
        for f in self._fontes_da_obra(o["tipo"], xs, o["linha"]):
            rotulo = f"{f['fonte']} {f['ref']}"
            if de.get("tipo") in (None, "imagem"):
                de["tipo"] = rotulo
            for a in ("nome", "material"):
                atual = self._classe_fonte(de.get(a)) if a in de else 9
                if a == "material" and a in de and at[a] in (0, None):
                    atual = 9
                if f[a] and not (a == "material" and at["material"] == 97) and atual is not None and f["ordem"] < atual:
                    at[a], de[a] = f[a], rotulo

    def _pior(self, o, a, z, fonte):
        """Recusa valor de fonte menos prioritária do que a que já preencheu o atributo. Devolve o texto da recusa ou None."""
        nova, atual = self._classe_fonte(fonte), self._classe_fonte(o["de"].get(a))
        if nova and atual and nova > atual and o["at"].get(a) not in (None, z):
            return f"{a}: fica {o['at'][a]}, de {o['de'][a]}, que tem prioridade sobre {fonte}"
        return None

    def _escreve(self, o, nome, material, fonte):
        """Nome e material dados na chamada, respeitando a prioridade das fontes."""
        avisos = []
        for a, z in (("nome", grande(nome)), ("material", material)):
            if z is not None:
                r = self._pior(o, a, z, fonte)
                if r:
                    avisos.append(r)
                else:
                    o["at"][a], o["de"][a] = z, fonte or "imagem"
        return avisos

    def _desacordos(self):
        """Onde as fontes não concordam com o que está gravado: [dict(k, atributo, vale, de, outra, fonte, mais_prioritaria)]."""
        out = []
        for k, o in self.est["ob"].items():
            for f in self._fontes_da_obra(o["tipo"], [q for q in o["x"] if q in self.est["cz"]], o["linha"]):
                for a, vale in (("tipo", o["tipo"]), ("nome", o["at"].get("nome")), ("material", o["at"].get("material"))):
                    if not f[a] or f[a] == vale or a == "material" and vale == 97:
                        continue
                    de = o["de"].get(a) or ("banco" if o["origem"] == "banco" else "valor inicial")
                    c = self._classe_fonte(de) if a != "tipo" or not de.startswith(f["fonte"]) else 9
                    out.append(dict(k=k, atributo=a, vale=vale, de=de, outra=f[a], fonte=f"{f['fonte']} {f['ref']}", mais_prioritaria=f["ordem"] < (c or 9)))
        return out

    def _faz(self, tipo, xs, extremos=None, vista=None, nome=None, material=None, fonte=None, origem="imagem"):
        """Cria a obra sobre um ou mais cruzamentos. A obra que já havia ali é trocada."""
        if str(tipo) not in map(str, self.tipos()):
            return dict(erro=f"O tipo {tipo} não existe na {self.modelo['modelo']} {self.modelo['versao']}.", tipos=self.tipos())
        cz = [self.est["cz"][k] for k in xs]
        x = cz[0]
        if any((c["t"] == "N") != (tipo == NIVEL) for c in cz):
            return dict(erro="Passagem em nível é só para cruzamento de via com ferrovia; ponte, vau, bueiro e túnel são só para cruzamento com água.")
        aviso = None
        if tipo == NIVEL:
            pts = [x["p"]]
        elif tipo == BUEIRO:
            eixo = self._eixo(sorted({h for c in cz for h in c["hs"]}), "H", x["p"], 150.0)
            if not eixo:
                if not extremos:
                    return dict(erro="Aqui a via passa sobre massa d'água sem linha de drenagem: dê os dois extremos do bueiro.")
                pts = [self._coord(q, vista) for q in extremos]
            else:
                if extremos:
                    r = self._extremos(extremos, vista, eixo)
                    if isinstance(r, dict):
                        return r
                    a, b = r
                else:
                    ss = []
                    for c in cz:
                        s, v = onde(eixo, c["p"])[0], self._eixo(c["vias"], c["m"], c["p"], 30.0)
                        an = abs(math.sin(ponto_em(eixo, s)[1] - ponto_em(v, onde(v, c["p"])[0])[1]))
                        meio = (self._larg(c) / 2 + self._v("bueiro_sobra_m")) / max(an, .4)
                        ss += [s - meio, s + meio]
                    a, b = max(0.0, min(ss)), min(comprimento(eixo), max(ss))
                    if a == 0 or b == comprimento(eixo):
                        aviso = "a drenagem acaba junto da via: o bueiro foi só até a ponta dela"
                    if b - a > self._v("bueiro_longo_m"):
                        return dict(erro=f"O bueiro ficaria com {b - a:.0f} m. Dê os extremos ou faça um por via.")
                pts = corta(eixo, a, b)
        else:
            eixo = self._eixo(sorted({v for c in cz for v in c["vias"]}), x["m"], x["p"])
            if extremos:
                r = self._extremos(extremos, vista, eixo)
                if isinstance(r, dict):
                    return r
                a, b = r
            else:
                f, ss = self._v("folga_margem_m"), []
                for c in cz:
                    s, med = onde(eixo, c["p"])[0], c["med"] or {}
                    if c["agua"]:
                        ss += [onde(eixo, c["agua"][0])[0], onde(eixo, c["agua"][-1])[0]]
                        ss += [min(ss) - f, max(ss) + f]
                    elif tipo in PONTES and med.get("sugere") in PONTES and med["trecho"][1] - med["trecho"][0] >= self._v("ponte_min_m"):
                        ss += [s + med["trecho"][0], s + med["trecho"][1]]
                    elif tipo == 101:
                        return dict(erro="O túnel não se vê na imagem: dê os dois extremos (as bocas) e a fonte.")
                    else:
                        n = self._v("ponte_padrao_m" if tipo in PONTES else "vau_padrao_m") / 2
                        ss += [s - n, s + n]
                a, b = max(0.0, min(ss)), min(comprimento(eixo), max(ss))
            pts = corta(eixo, a, b)
        velhas = [i for i, o in self.est["ob"].items() if any(k in o["x"] or self._cobre(o, self.est["cz"][k]) for k in xs)]
        k = self._cria(tipo, None if tipo == BUEIRO else x["m"], pts, list(xs), self._atributos_iniciais(tipo, x["m"], [v for c in cz for v in c["vias"]]), {}, origem)
        o = self.est["ob"][k]
        for i in velhas:
            v = self.est["ob"].pop(i)
            if v["db"]:
                if o["db"]:
                    self.est["apaga"].append(v)
                else:
                    o.update(db=v["db"], gravada=v["gravada"])
            if v["at"].get("nome"):
                o["at"]["nome"], o["de"]["nome"] = v["at"]["nome"], v["de"].get("nome", "banco")
        self._usa_fontes(o)
        o["de"].setdefault("tipo", "imagem")
        if fonte:
            o["de"]["tipo"] = fonte
        aviso = "; ".join(self._escreve(o, nome, material, fonte) + ([aviso] if aviso else [])) or None
        for q in xs:
            self.est["cz"][q].update(visto=True, fora=None)
        return {a: b for a, b in dict(id=f"O{k}", tipo=NOMES[tipo], cruzamentos=[f"X{q}" for q in xs], comprimento_m=round(comprimento(pts), 1) if len(pts) > 1 else None, trocou=[f"O{i}" for i in velhas], nome=o["at"]["nome"], aviso=aviso).items() if b}

    def _varios(self, acao, xs, f, **dados):
        ns, ruim = self._pega(xs)
        if ruim:
            return ruim
        self._antes()
        feitas = [dict(r, **({"x": f"X{k}"} if "erro" in r else {})) for k in ns for r in [f(k)]]
        self._guardar(acao, cruzamentos=[f"X{k}" for k in ns], **dados)
        erros = [r for r in feitas if "erro" in r]
        return dict(feitas=len(feitas) - len(erros), obras=[r for r in feitas if "erro" not in r][:30], **(dict(erros=erros) if erros else {}), por_decidir=len(self._abertos()), por_ver=len(self._por_ver()))

    def ponte(self, x, extremos=None, vista=None, tipo=203, nome=None, material=None, fonte=None):
        """Ponte no cruzamento. x: um código ou uma lista, uma ponte por cruzamento. extremos: os dois encontros, em pixels da vista ou em metros.

        Sem extremos usa as margens da massa d'água, ou a borda reta medida na imagem, ou 12 m. tipo: 201 móvel, 202 pênsil, 203 fixa, 204 estaiada, 205 flutuante. material: 1 alvenaria, 2 concreto, 3 metal, 5 madeira; só com indício.
        """
        if tipo not in PONTES:
            return dict(erro="Ponte é 201 a 205.")
        return self._varios("ponte", x, lambda k: self._faz(tipo, [k], extremos, vista, nome, material, fonte), tipo=tipo)

    def vau(self, x, construido=False, extremos=None, vista=None, nome=None, fonte=None):
        """Vau: a via passa por dentro da água ou pelo leito. construido=True quando há laje ou calçamento no fundo."""
        return self._varios("vau", x, lambda k: self._faz(402 if construido else 401, [k], extremos, vista, nome, None, fonte), construido=construido)

    def bueiro(self, x, juntos=False, extremos=None, vista=None, nome=None, material=None, fonte=None):
        """Bueiro ou galeria: a drenagem passa por baixo do aterro. A linha segue a drenagem, de uma saia do aterro à outra.

        x: um código ou uma lista, um bueiro por cruzamento. juntos=True: um bueiro só para todos (pista dupla, via ao lado da ferrovia, galeria sob várias ruas).
        """
        if juntos:
            ns, ruim = self._pega(x)
            if ruim:
                return ruim
            self._antes()
            r = self._faz(BUEIRO, ns, extremos, vista, nome, material, fonte)
            if "erro" not in r:
                self._guardar("bueiro", cruzamentos=[f"X{k}" for k in ns], juntos=True)
            return dict(r, por_decidir=len(self._abertos()))
        return self._varios("bueiro", x, lambda k: self._faz(BUEIRO, [k], extremos, vista, nome, material, fonte))

    def tunel(self, x, extremos=None, vista=None, nome=None, material=None, fonte=None):
        """Túnel de via ou ferrovia por baixo da água. extremos: as duas bocas. Precisa de fonte, porque a imagem só mostra as bocas."""
        if not fonte:
            return dict(erro="Diga a fonte: DNIT, projeto, carta antiga, operador.")
        return self._varios("tunel", x, lambda k: self._faz(101, [k], extremos, vista, nome, material, fonte), fonte=fonte)

    def barragem(self, x, dique=False, extremos=None, vista=None, nome=None, fonte=None):
        """Via que passa por cima da barragem ou do dique: 601 ou 602 no trecho da via. Só na EDGV Topo 2.0; na 1.4 use sem_obra(x, "sobre barragem")."""
        return self._varios("barragem", x, lambda k: self._faz(602 if dique else 601, [k], extremos, vista, nome, None, fonte), dique=dique)

    def passagem(self, x, nome=None, fonte=None):
        """Passagem em nível: via e ferrovia se cruzam no chão. Ponto na camada auxiliar aux_passagem_nivel_p, porque a EDGV Topo não tem essa classe."""
        return self._varios("passagem", x, lambda k: self._faz(NIVEL, [k], nome=nome, fonte=fonte))

    def aceitar(self, x):
        """Aceita a sugestão do programa nos cruzamentos que você olhou e concorda."""
        def f(k):
            c = self.est["cz"][k]
            s = NIVEL if c["t"] == "N" else (c["med"] or {}).get("sugere")
            return self._faz(s, [k]) if s is not None else dict(erro="Sem sugestão: decida com ponte(), bueiro() ou vau().")
        return self._varios("aceitar", x, f)

    def confirmar(self, x):
        """Cruzamento que já veio resolvido no banco: você olhou e está certo."""
        ns, ruim = self._pega(x)
        if ruim:
            return ruim
        nada = [f"X{k}" for k in ns if not self._resolve(self.est["cz"][k], k)]
        if nada:
            return dict(erro=f"Ainda sem obra: {', '.join(nada)}.")
        self._antes()
        for k in ns:
            self.est["cz"][k]["visto"] = True
        self._guardar("confirmar", cruzamentos=[f"X{k}" for k in ns])
        return dict(confirmados=len(ns), por_ver=len(self._por_ver()))

    def sem_obra(self, x, motivo):
        """O cruzamento não tem obra: a drenagem está desenhada fora do lugar, a via não passa ali, ferrovia sem trilhos... O motivo vai para o relatório. O DSGTools vai apontar esse cruzamento."""
        ns, ruim = self._pega(x)
        if ruim or not motivo:
            return ruim or dict(erro="Diga o motivo.")
        com = [f"X{k}" for k in ns if any(r[0] == "O" for r in self._resolve(self.est["cz"][k], k))]
        if com:
            return dict(erro=f"Já têm obra: {', '.join(com)}. Exclua a obra antes.")
        self._antes()
        for k in ns:
            self.est["cz"][k].update(fora=motivo, visto=True)
        self._guardar("sem_obra", cruzamentos=[f"X{k}" for k in ns], motivo=motivo)
        return dict(sem_obra=len(ns), por_decidir=len(self._abertos()))

    def avulsa(self, tipo, pontos, vista=None, motivo=None, nome=None, material=None, fonte=None):
        """Obra vista na imagem onde a água não está no banco. Ponte e vau: dois pontos sobre a via. Bueiro: a linha dele, ponto a ponto. motivo: por que não há drenagem ali."""
        if not motivo:
            return dict(erro="Diga o motivo: por exemplo, 'drenagem menor que o mínimo, não extraída'.")
        self._prepara()
        ps = [self._coord(q, vista) for q in pontos]
        if tipo == BUEIRO:
            m, ks, pts = None, [], ps
        elif tipo in PONTES + VAUS + (101,):
            meio = ((ps[0][0] + ps[-1][0]) / 2, (ps[0][1] + ps[-1][1]) / 2)
            c = sorted((v["g"].distance(ponto(meio)), v["k"]) for m in "RF" for v in self._perto(m, ponto(meio), 20))
            if not c:
                return dict(erro="Não há via nem ferrovia a menos de 20 m desses pontos.")
            m, ks = c[0][1][0], [c[0][1]]
            eixo = self._eixo(ks, m, meio)
            r = self._extremos(ps, None, eixo)
            if isinstance(r, dict):
                return r
            pts = corta(eixo, *r)
        else:
            return dict(erro="Avulsa serve para ponte, vau, bueiro e túnel.")
        self._antes()
        k = self._cria(tipo, m, pts, [], self._atributos_iniciais(tipo, m, ks), dict(tipo=fonte or "imagem"), "avulsa")
        o = self.est["ob"][k]
        self._usa_fontes(o)
        aviso = self._escreve(o, nome, material, fonte)
        self.est["justificados"].append(dict(id=k, tipo="sem_agua", motivo=motivo))
        self._guardar("avulsa", obra=f"O{k}", motivo=motivo)
        return dict(id=f"O{k}", tipo=NOMES[tipo], comprimento_m=round(comprimento(pts), 1), **(dict(aviso="; ".join(aviso)) if aviso else {}))

    def corrigir(self, o, extremos, vista=None):
        """Acerta o começo e o fim de uma obra, sem mudar os atributos."""
        ns, ruim = self._pega(o, "ob")
        if ruim:
            return ruim
        x = self.est["ob"][ns[0]]
        if x["tipo"] == NIVEL:
            return dict(erro="A passagem em nível fica no cruzamento das linhas; se está fora do lugar, exclua e marque o cruzamento certo.")
        meio = ponto_em(x["linha"], comprimento(x["linha"]) / 2)[0]
        m = "H" if x["tipo"] == BUEIRO else x["m"]
        ks = [v["k"] for v in self._perto(m, linha(x["linha"]), .5) if v["g"].intersection(linha(x["linha"]).buffer(.5, 4)).length() > 1]
        eixo = self._eixo(ks, m, meio) if ks else None
        if eixo is None:
            if x["tipo"] != BUEIRO:
                return dict(erro="A obra não está sobre nenhuma linha: exclua e refaça no cruzamento.")
            pts = [self._coord(q, vista) for q in extremos]
        else:
            r = self._extremos(extremos, vista, eixo)
            if isinstance(r, dict):
                return r
            pts = corta(eixo, *r)
        self._antes()
        x.update(linha=[list(p) for p in pts], mudou="geo")
        self._guardar("corrigir", obra=f"O{ns[0]}")
        return dict(id=f"O{ns[0]}", comprimento_m=round(comprimento(pts), 1))

    def identificar(self, o, nome=None, material=None, tipo=None, situacao_fisica=None, posicao_pista=None, nr_pistas=None, nr_faixas=None, fonte=None):
        """Completa os atributos de uma ou mais obras. tipo só troca dentro da mesma família (203 por 204, 401 por 402); para trocar ponte por bueiro, chame bueiro() no cruzamento."""
        ns, ruim = self._pega(o, "ob")
        if ruim:
            return ruim
        if (nome or tipo) and not fonte:
            return dict(erro="Diga a fonte do nome ou do tipo.")
        if tipo is not None and any(familia(self.est["ob"][k]["tipo"]) != familia(tipo) for k in ns):
            return dict(erro="Isso muda a obra, não só o atributo: chame ponte(), vau() ou bueiro() no cruzamento.")
        pior = [f"O{k}, {r}" for k in ns for a, z in (("nome", grande(nome)), ("material", material), ("tipo", tipo)) if z is not None for r in [self._pior(dict(self.est["ob"][k], at=dict(self.est["ob"][k]["at"], tipo=self.est["ob"][k]["tipo"])), a, z, fonte)] if r]
        if pior:
            return dict(erro="Dado oficial vale mais que carta antiga, e carta antiga mais que dado não oficial. Se o valor atual está errado, diga ao operador.", detalhe=pior[:10])
        self._antes()
        for k in ns:
            x = self.est["ob"][k]
            if tipo is not None:
                x["tipo"], x["de"]["tipo"] = tipo, fonte
            for a, z in dict(nome=None if nome is None else grande(nome) or "", material=material, situacao_fisica=situacao_fisica, posicao_pista=posicao_pista, nr_pistas=nr_pistas, nr_faixas=nr_faixas).items():
                if z is not None:
                    x["at"][a], x["de"][a] = (z if z != "" else None) if a not in ("nr_pistas", "nr_faixas") else str(z), fonte or "imagem"
            x["mudou"] = x["mudou"] or "at"
        self._guardar("identificar", obras=[f"O{k}" for k in ns], fonte=fonte)
        return dict(mudadas=len(ns), regras_a_conferir=[dict(id=f"O{k}", campo=c, descricao=t) for k in ns for cam, at in self._finais(self.est["ob"][k]) for c, t, _ in self._erros_de_atributo(cam, at)][:20])

    def excluir(self, o, motivo):
        """Tira a obra. Se já estava no banco, a via ou a drenagem volta a ser um trecho só quando você gravar."""
        ns, ruim = self._pega(o, "ob")
        if ruim or not motivo:
            return ruim or dict(erro="Diga o motivo.")
        self._antes()
        for k in ns:
            x = self.est["ob"].pop(k)
            self.est["fora"].append(dict(o=NOMES[x["tipo"]], p=r1(x["linha"][0]), motivo=motivo))
            if x["db"]:
                self.est["apaga"].append(x)
        self._guardar("excluir", obras=[f"O{k}" for k in ns], motivo=motivo)
        return dict(excluidas=len(ns), por_decidir=len(self._abertos()))

    # ============================================================== fontes
    def fontes(self, camada, classe, rotulo=None, campo_tipo=None, campo_nome=None, campo_material=None, mapa=None):
        """Lê obras de uma camada aberta no projeto. classe: "oficial" (DNIT, IBGE, ANA...), "carta_antiga" (do Exército) ou "nao_oficial"; é a prioridade no nome e no material.

        campo_tipo e mapa traduzem o tipo da camada: campo_tipo="tipo", mapa={"Ponte": 203, "Bueiro": 501}. Sem campo_tipo, tudo é ponte. A fonte diz o que existe e os atributos; a posição e o comprimento saem da imagem em uso. Não lê o OpenStreetMap: para dúvida, consultar_osm().
        """
        self._prepara()
        nome, l = self._le_fonte(camada, classe, rotulo, campo_tipo, campo_nome, campo_material, mapa)
        if nome is None:
            return l
        self._antes()
        ja, n = {(f["fonte"], f["ref"]) for f in self.est["fontes"].values()}, 0
        for f in l:
            if (f["fonte"], f["ref"]) in ja:
                continue
            g, sit = linha(f["linha"]) if len(f["linha"]) > 1 else ponto(f["p"]), None
            if f["tipo"] in PONTES + (101,) and not self._perto("H", g, 25) and (self._massa.isEmpty() or self._massa.distance(g) > 25) and any(g.crosses(v["g"]) for m in "RF" for v in self._perto(m, g)):
                sit = "de outra subfase: passa sobre ou sob outra via e não há água por perto, é viaduto ou túnel de terra"
            self.est["fontes"][str(max(map(int, self.est["fontes"]), default=0) + 1)] = dict(f, sit=sit)
            n += 1
        lido = f"{nome} ({CLASSES[classe][1] if classe == 'carta_antiga' else classe.replace('nao_', 'não ')})"
        self.est["fontes_lidas"] = [x for x in self.est["fontes_lidas"] if not x.startswith("nenhuma") and x != lido] + [lido]
        for o in self.est["ob"].values():  # completa o que já tinha sido decidido
            antes = json.dumps(o["at"], sort_keys=True)
            self._usa_fontes(o)
            if json.dumps(o["at"], sort_keys=True) != antes:
                o["mudou"] = o["mudou"] or "at"
        self._guardar("fontes", fonte=lido, obras=n)
        soltas = [f"F{i}" for i, f in self.est["fontes"].items() if not f["sit"] and not any(self._fonte_em(f, x) for x in self.est["cz"].values())]
        return dict(lidas=len(l), novas=n, por_tipo=dict(collections.Counter(NOMES[f["tipo"]] for f in l)), longe_de_cruzamento=[dict(id=i, tipo=NOMES[(f := self.est["fontes"][i[1:]])["tipo"]], centro=r1(f["p"]), texto=f["texto"]) for i in soltas][:20],
                    o_que_fazer="fonte longe de cruzamento: olhe com ver(centro=...); use avulsa() se a obra existe, ou descartar_fonte()" if soltas else None)

    def consultar_osm(self, x, motivo):
        """Última saída para uma dúvida: o que o OpenStreetMap diz em volta de cruzamentos ou de pontos [[x, y]]. Devolve palavras, sem posição, e não escreve nada. A obra se desenha pela imagem."""
        self._prepara()
        if x and isinstance(x, (list, tuple)) and isinstance(x[0], (list, tuple)):
            return self._consulta_osm([(str(r1(p)), p) for p in x], motivo)
        ns, ruim = self._pega(x)
        return ruim or self._consulta_osm([(f"X{k}", self.est["cz"][k]["p"]) for k in ns], motivo)

    def _fontes_abertas(self):
        """Fontes sem obra da mesma família por perto e não descartadas."""
        out = []
        for i, f in self.est["fontes"].items():
            if f["sit"]:
                continue
            g = linha(f["linha"]) if len(f["linha"]) > 1 else ponto(f["p"])
            d = self._v("fonte_perto_m")
            if any(familia(o["tipo"]) == familia(f["tipo"]) and (linha(o["linha"]) if len(o["linha"]) > 1 else ponto(o["linha"][0])).distance(g) <= d for o in self.est["ob"].values()):
                continue
            if f["tipo"] == NIVEL and any(self._fonte_em(f, x) and str((self._resolve(x, k) or [""])[0]).startswith("outra") for k, x in self.est["cz"].items()):
                continue
            out.append(i)
        return out

    def descartar_fonte(self, f, motivo):
        """A fonte não vale: a obra não existe mais, o tipo está errado, é de outra subfase."""
        ns = self._numeros(f)
        if not motivo or any(k not in self.est["fontes"] for k in ns):
            return dict(erro="Diga o motivo." if not motivo else "Fonte inexistente.")
        self._antes()
        for k in ns:
            self.est["fontes"][k]["sit"] = f"descartada: {motivo}"
        self._guardar("descartar_fonte", fontes=ns, motivo=motivo)
        return dict(por_resolver=len(self._fontes_abertas()))

    # =============================================================== visão
    def _desenho_obras(self):
        return [("", "G" if o["tipo"] == BUEIRO else "P" if o["tipo"] in VAUS else "L", "p" if len(o["linha"]) == 1 else "l", o["linha"][0] if len(o["linha"]) == 1 else [o["linha"]]) for o in self.est["ob"].values()]

    def ver_cruzamentos(self, ids=None, pagina=1, colunas=3, linhas=3, px=330, lado=90.0):
        """Folha de nove cruzamentos: à esquerda a imagem limpa, à direita com vias (amarelo), ferrovia (branco), drenagem e margens (azul) e obras (rosa ponte, vermelho bueiro, lilás vau). Olhe o arquivo.

        Sem ids, mostra os que ainda não foram vistos ou decididos. lado: largura mínima de cada quadro em metros; 45 aproxima, 250 mostra o vale.
        """
        self._prepara()
        l = self._numeros(ids) if ids else sorted(set(self._abertos()) | set(self._por_ver()), key=int)
        casos = []
        for k in l:
            x = self.est["cz"].get(k)
            if x:
                r = self._resolve(x, k)
                t = NOMES.get((x["med"] or {}).get("sugere"), "") if x["t"] == "A" else "via x ferrovia"
                r = ", ".join(NOMES[self.est["ob"][q[1:]]["tipo"]] if q[0] == "O" else q for q in r)
                casos.append((f"X{k} {'[' + r + ']' if r else '? ' + t}  {self._quem(x)}"[:74], x["p"], comprimento(x["agua"]) if x["agua"] else 0))
        arq, lote = self._folha(casos, f"cruzamentos_{lado:.0f}m", pagina, colunas, linhas, px, lado)
        ks = l[(pagina - 1) * colunas * linhas:pagina * colunas * linhas]
        return dict(arquivo=arq, paginas=math.ceil(len(casos) / (colunas * linhas)), cruzamentos=[{a: b for a, b in x.items() if a not in ("centro", "visto")} for x in self.lista(ks)] if ks else [])

    def ver(self, x=None, janela=None, centro=None, lado=None, vetor=True, px=1000):
        """Imagem de um cruzamento (x="X7"), de uma obra (x="O3"), de uma janela, de um centro em metros, ou da área inteira. Olhe o arquivo devolvido; os pixels dele servem de extremos=, com vista=.

        Círculo amarelo: por decidir; verde: decidido; branco: fonte. vetor=False dá a imagem limpa.
        """
        self._prepara()
        if x:
            k = str(x)
            if k[:1] in "Oo":
                o = self.est["ob"].get(k[1:])
                if not o:
                    return dict(erro=f"{k} não existe.")
                l = comprimento(o["linha"]) if len(o["linha"]) > 1 else 0
                centro, lado = ponto_em(o["linha"], l / 2)[0] if l else o["linha"][0], lado or max(100.0, 2 * l)
            else:
                c = self.est["cz"].get(k.lstrip("Xx"))
                if not c:
                    return dict(erro=f"{k} não existe.")
                centro, lado = c["p"], lado or max(100.0, 1.8 * (comprimento(c["agua"]) if c["agua"] else 0))
        ab = self._fontes_abertas()
        marcas = [(c["p"], "#40ff40" if self._resolve(c, k) else "#ffff00", f"X{k}") for k, c in self.est["cz"].items()]
        marcas += [(f["p"], "#ffffff", f"F{i}") for i, f in self.est["fontes"].items() if i in ab]
        return self._vista(janela, centro, lado, vetor, px, marcas)

    # =========================================================== validação
    def _finais(self, o):
        """Atributos que a obra leva para o banco: [(camada, {atributo: valor})]."""
        t, a = o["tipo"], o["at"]
        out, nome = [], a.get("nome")
        if t == NIVEL:
            return [(NIV, dict(nome=nome, observacao=f"Passagem em nível. Fonte: {o['de'].get('tipo', 'banco')}."))]
        if t != BUEIRO:
            v = dict(tipo_elemento_viario=t, nome_elemento_viario=nome, material_construcao_elemento_viario=a["material"], posicao_pista_elemento_viario=a["posicao_pista"])
            if o["m"] == "F":
                v.pop("posicao_pista_elemento_viario")
                v["posicao_relativa"] = 6 if t == 101 else 3
            else:
                v.update(nr_pistas=a["nr_pistas"], nr_faixas=a["nr_faixas"])
            out.append((VIA if o["m"] == "R" else FER, v))
        if t == BUEIRO or self._v("grava_nos_dois_lugares")[self.est["modelo"]] and t not in BARRAGENS:
            v = {n["nome"]: INICIAL.get(n["nome"]) for n in self._atributos(ELE)}
            mod = 97 if t in (BUEIRO,) else 5 if o["m"] == "F" else 4
            pf = {n: numero(a[n], 1) if mod == 4 and t not in VAUS else "0" if mod != 4 else a[n] for n in ("nr_pistas", "nr_faixas")}
            v.update(nome=nome, tipo=t, material_construcao=a["material"], modal_uso=mod, posicao_pista=a["posicao_pista"] if mod == 4 else 97, situacao_fisica=a["situacao_fisica"], **pf)
            out.append((ELE, v))
        if t == BUEIRO and self._v("galeria_na_drenagem"):
            out.append((HID, dict(em_galeria_bueiro=1)))
        return out

    def _apontamentos(self):
        """[(tipo, descrição, id, ponto)]. 'incomum' é para conferir, o resto é erro."""
        self._prepara()
        out, ob, cz, just = [], self.est["ob"], self.est["cz"], {(x["id"], x["tipo"]) for x in self.est["justificados"]}

        def ap(t, d, k, p, codigo=None):
            if (k, codigo or t) not in just:
                out.append((t, d, f"O{k}", p))
        for k, x in cz.items():
            r = [q for q in self._resolve(x, k) if q[0] == "O"]
            if not self._resolve(x, k):
                out.append(("por_decidir", f"Cruzamento sem decisão: {self._quem(x)}", f"X{k}", x["p"]))
            elif not x["visto"]:
                out.append(("por_ver", "Cruzamento ainda não olhado: confirme com confirmar()", f"X{k}", x["p"]))
            fs = {familia(ob[q[1:]]["tipo"]) for q in r}
            if len(r) > 1:
                out.append(("repetida", f"Duas obras no mesmo cruzamento: {', '.join(r)}" + (" (tipos diferentes)" if len(fs) > 1 else ""), f"X{k}", x["p"]))
        vias = [v["g"] for m in "RF" for v in self.L[m].values()]
        ind = indice(vias)
        for k, o in ob.items():
            t = o["tipo"]
            if t == NIVEL:
                if not any(x["t"] == "N" and math.dist(x["p"], o["linha"][0]) < 2 for x in cz.values()):
                    ap("fora", "Passagem em nível fora do cruzamento de via com ferrovia", k, o["linha"][0])
                continue
            n, g = comprimento(o["linha"]), linha(o["linha"])
            meio = ponto_em(o["linha"], n / 2)[0]
            if t == BUEIRO:
                if not any(vias[i].intersects(g) for i in ind.intersects(g.boundingBox())):
                    ap("fora", "O bueiro não passa por baixo de nenhuma via", k, meio)
                if n > self._v("bueiro_longo_m") + .5:
                    ap("incomum", f"Bueiro de {n:.0f} m: confira se a drenagem passa mesmo por baixo o tempo todo", k, meio, "comprimento")
            else:
                if n < self._v("ponte_min_m") - .05 and t in PONTES:
                    ap("incomum", f"Ponte de {dec(n)} m: menor que isso costuma ser bueiro", k, meio, "comprimento")
                if n > self._v("ponte_longa_m") and t in PONTES and not any(cz[q]["agua"] for q in o["x"] if q in cz):
                    ap("incomum", f"Ponte de {n:.0f} m sobre rio de uma linha só: confira as cabeceiras", k, meio, "comprimento")
                tem = False
                for x in (cz[q] for q in o["x"] if q in cz):
                    if x["agua"] and linha(x["agua"]).difference(g.buffer(.3, 4)).length() > .5:
                        if self._em_aterro(g, comprimento(x["agua"])):
                            ap("incomum", f"A ponte cobre só parte dos {comprimento(x['agua']):.0f} m de água: confira se o resto é aterro", k, meio, "aterro")
                            continue
                        ap("curta", f"A obra não vai de uma margem à outra: a água tem {comprimento(x['agua']):.0f} m ali", k, meio)
                for x in cz.values():
                    tem = tem or x["t"] == "A" and x["m"] == o["m"] and self._cobre(o, x)
                if not tem and not self._perto("H", g, .5) and (self._massa.isEmpty() or self._massa.distance(g) > .5):
                    ap("sem_agua", "A obra não passa sobre drenagem nem massa d'água do banco", k, meio)
                if t == 401 and any(inteiro(v["at"].get("revestimento")) == 3 for v in self._perto("R", g, .1) if v["g"].intersection(g.buffer(.1, 2)).length() > 1):
                    ap("incomum", "Vau natural em via pavimentada", k, meio, "revestimento")
            for cam, at in self._finais(o):
                for campo, texto, grau in self._erros_de_atributo(cam, at) if cam in (VIA, FER, ELE) else []:
                    if campo in at:
                        ap("incomum" if grau == "incomum" else "atributo", texto, k, meio, campo)
        ks = [k for k, o in ob.items() if len(o["linha"]) > 1]
        gs = [linha(ob[k]["linha"]) for k in ks]
        ind = indice(gs)
        for i, k in enumerate(ks):
            for j in ind.intersects(gs[i].boundingBox()):
                if j > i and ob[ks[j]]["m"] == ob[k]["m"] and gs[i].intersection(gs[j].buffer(.3, 4)).length() > 1:
                    ap("repetida", f"Em cima de O{ks[j]}", k, ob[k]["linha"][0])
        for d in self._desacordos():
            if d["mais_prioritaria"]:
                o = ob[d["k"]]
                ap("incomum", f"{d['atributo']}: está {d['vale'] or 'vazio'} ({d['de']}), e {d['fonte']}, com prioridade, traz {d['outra']}. Use identificar() ou justifique", d["k"], o["linha"][len(o["linha"]) // 2], f"fonte_{d['atributo']}")
        for i in self._fontes_abertas():
            f = self.est["fontes"][i]
            perto = [f"X{k} ({', '.join(NOMES[ob[q[1:]]['tipo']] if q[0] == 'O' else q for q in self._resolve(x, k)) or 'por decidir'})" for k, x in cz.items() if self._fonte_em(f, x)]
            out.append(("fonte", f"{f['fonte']} diz {NOMES[f['tipo']]}" + (f"; aqui está {', '.join(perto)}" if perto else ", longe de cruzamento") + ". Troque a obra ou descarte a fonte com motivo", f"F{i}", f["p"]))
        return out

    def justificar(self, o, tipo, motivo):
        """Registra por que um apontamento de obra não é erro. tipo é o do apontamento (sem_agua, curta, fora); em 'incomum', o nome do atributo, 'comprimento', 'aterro', 'revestimento', 'fonte_tipo', 'fonte_nome' ou 'fonte_material'."""
        ns, ruim = self._pega(o, "ob")
        if ruim or not motivo:
            return ruim or dict(erro="Diga o motivo.")
        if tipo in ("atributo", "repetida", "por_decidir"):
            return dict(erro="Este apontamento se corrige, não se justifica.")
        self._antes()
        self.est["justificados"] += [dict(id=k, tipo=tipo, motivo=motivo) for k in ns]
        self._guardar("justificar", obra=o, tipo=tipo, motivo=motivo)
        return dict(justificados=len(self.est["justificados"]))

    def validar(self, camada=True):
        """Cruzamentos sem decisão ou não vistos, obra que não cobre a água, bueiro que não passa sob a via, repetidas, atributos e fontes em desacordo."""
        e = self._apontamentos()
        if camada:
            self._memoria("Interseção: apontamentos", "Point", self.est["crs"], ["tipo", "descricao", "id"], [(ponto(q), [t, d, k]) for t, d, k, q in e], "#ff0000", 2.5)
        s = collections.Counter(t for t, _, _, _ in e)
        return dict(erros=sum(v for t, v in s.items() if t != "incomum"), incomuns=s["incomum"], resumo=dict(s), exemplos=[dict(tipo=t, descricao=d, id=k, centro=r1(q)) for t, d, k, q in sorted(e, key=lambda x: x[0] == "incomum")][:40])

    # ============================================================ gravação
    def _geom(self, pts, t, camada):
        """Linha ou ponto no sistema da camada; vértice que já existia volta com a coordenada original, bit a bit."""
        q = []
        for p in pts:
            o = self.orig.get(tuple(p)) if t["para"] == t["orig"] else None
            if o is None:
                z = t["tr"].transform(QgsPointXY(*p))
                o = (z.x(), z.y())
            q.append(QgsPointXY(*o))
        g = QgsGeometry.fromPolylineXY(q) if len(q) > 1 else QgsGeometry.fromPointXY(q[0])
        if QgsWkbTypes.isMultiType(camada.wkbType()):
            g.convertToMultiType()
        return g

    def _tg(self, c):
        ref = self._id_camada(VIA) or c
        return dict(tr=self._tr(self.est["crs"], c.crs()), para=c.crs().authid(), orig=ref.crs().authid())

    @staticmethod
    def _nova_feicao(c, g, at):
        f = QgsFeature(c.fields())
        f.setGeometry(g)
        u = str(uuid.uuid4())
        for a, z in dict(at, id=u, geocodigo=u).items():
            if a in c.fields().names():
                f.setAttribute(a, NULL if z is None else z)
        return f

    def gravar(self, mesmo_com_pendencias=False, salvar=False):
        """Divide a via, a ferrovia e a drenagem nas pontas de cada obra, escreve os atributos e as linhas de infra_elemento_viario_l. Deixa em edição, para o operador conferir e salvar.

        Regravar só mexe no que mudou. Obra desfeita: o trecho volta a ser um só com as vizinhas iguais.
        """
        self._prepara(True)
        v = self.validar()
        pend = {k: x for k, x in dict(erros=v["erros"], fontes_nao_consultadas=not self.est["fontes_lidas"]).items() if x}
        pend, rev = self._divide(pend)
        if pend and not mesmo_com_pendencias:
            return dict(erro="Há pendências; resolva ou chame com mesmo_com_pendencias=True e diga por quê.", pendencias=pend, para_o_revisor=rev, exemplos=v["exemplos"][:8])
        ob = self.est["ob"]
        muda = {k: o for k, o in ob.items() if o["mudou"]}
        precisa = {c for o in muda.values() for c, _ in self._finais(o)}
        falta = [c for c in precisa if self._id_camada(c) is None]
        if falta:
            return dict(erro=f"Não estão abertas: {', '.join(falta)}. Use criar_camadas().")
        M = {m: Malha(self.L[m]) for m in "RFH"}
        ele_sai, niv_sai, ele_muda, niv_novos, ele_novas, sem_linha = [], [], [], [], [], []
        geo = {k: o for k, o in muda.items() if o["mudou"] == "geo" or o["gravada"] and familia(o["gravada"]["tipo"]) != familia(o["tipo"])}
        for o in list(geo.values()) + self.est["apaga"]:  # 1: desfaz o que havia
            d = o["db"] or {}
            for m in "RF":
                M[m].tira([k for k in d.get("via", []) if k[0] == m], VAZIO_VIA)
            M["H"].tira(d.get("hid", []), dict(em_galeria_bueiro=2))
            ele_sai += [d["ele"]] if "ele" in d else []
            niv_sai += [d["niv"]] if "niv" in d else []
        onde_ficou = {}
        for k, o in muda.items():  # 2: põe
            fin = dict(self._finais(o))
            if k not in geo:
                d = o["db"] or {}
                for q in d.get("via", []):
                    M[q[0]].v[q]["at"].update({a: z for a, z in fin[VIA if q[0] == "R" else FER].items() if a in M[q[0]].v[q]["at"]})
                    M[q[0]].tocadas.add(q)
                if "ele" in d:
                    ele_muda.append((d["ele"], fin[ELE]))
                if "niv" in d:
                    niv_sai.append(d["niv"])
                    niv_novos.append((o["linha"], fin[NIV]))
                continue
            if o["tipo"] == NIVEL:
                niv_novos.append((o["linha"], fin[NIV]))
                continue
            m = "H" if o["tipo"] == BUEIRO else o["m"]
            val = {a: z for a, z in fin.get({"H": HID, "R": VIA, "F": FER}[m], {}).items() if a not in ("nr_pistas", "nr_faixas")}
            r = M[m].poe([tuple(p) for p in o["linha"]], val, self._v("sobre_linha_m"), self._v("ponta_min_m"))
            if r:
                onde_ficou[k] = (m, r[0])
            elif m != "H":
                sem_linha.append(f"O{k}")
        if sem_linha:
            return dict(erro=f"Não achei a linha embaixo de {', '.join(sem_linha)}: a via mudou depois da decisão. Rode cruzamentos() e refaça.")
        for k, o in geo.items():  # 3: vértice comum onde a obra e a outra linha se cruzam
            if o["tipo"] == NIVEL:
                self._no_comum(M, [("R", M["R"].em(o["linha"][0], .5)), ("F", M["F"].em(o["linha"][0], .5))])
                continue
            m, ks = onde_ficou.get(k, (None, []))
            if not ks:
                continue
            g = linha(o["linha"]).buffer(.5, 4)
            for n in "RF" if m == "H" else "H":
                self._no_comum(M, [(m, ks), (n, [i for i, x in M[n].v.items() if linha(x["pts"]).intersects(g)])])
        for k, o in geo.items():
            fin = dict(self._finais(o))
            if o["tipo"] == NIVEL:
                continue
            m, ks = onde_ficou.get(k, (None, []))
            if ks:
                ls = [M[m].v[i]["pts"] for i in ks if i in M[m].v]
                o["linha"] = [list(p) for p in (emenda(ls, .05) or max(ls, key=comprimento))]
            if ELE in fin:
                ele_novas.append((o["linha"], fin[ELE]))
        cont = collections.Counter()
        usadas = [(CAM, M[m]) for m, CAM in (("R", VIA), ("F", FER), ("H", HID)) if M[m].tocadas or M[m].apagadas]
        camadas = [c for c, _ in usadas] + ([ELE] if ele_sai or ele_muda or ele_novas else []) + ([NIV] if niv_sai or niv_novos else [])
        for n in camadas:
            c = self._id_camada(n)
            if not c.isEditable() and not c.startEditing():
                return dict(erro=f"A camada {n} não aceita edição.")
        for n, ma in usadas:  # 4: escreve
            c, nomes = self._id_camada(n), self._id_camada(n).fields().names()
            c.beginEditCommand("Agente de interseção")
            t, letra, novas = self._tg(c), {VIA: "R", FER: "F", HID: "H"}[n], []
            for fid in ma.apagadas:
                c.deleteFeature(fid)
                cont[f"{n}: unidas de volta"] += 1
            for k in sorted(ma.tocadas):
                x, velho = ma.v[k], self.L[letra].get(k)
                if x["fid"] is None:
                    novas.append(self._nova_feicao(c, self._geom(x["pts"], t, c), x["at"]))
                    continue
                if velho is None or velho["pts"] != x["pts"]:
                    c.changeGeometry(x["fid"], self._geom(x["pts"], t, c))
                f = c.getFeature(x["fid"])
                for a, z in x["at"].items():
                    if a in nomes and limpo(f[a]) != z:
                        c.changeAttributeValue(x["fid"], nomes.index(a), NULL if z is None else z)
                cont[f"{n}: alteradas"] += 1
            ok = c.addFeatures(novas) if novas else True
            cont[f"{n}: trechos novos"] += len(novas)
            c.endEditCommand()
            if not ok:
                return dict(erro=f"O QGIS recusou feições em {n}.")
        for n, sai, novos, muda_at in ((ELE, ele_sai, ele_novas, ele_muda), (NIV, niv_sai, niv_novos, [])):
            if n not in camadas:
                continue
            c = self._id_camada(n)
            nomes, t = c.fields().names(), self._tg(c)
            c.beginEditCommand("Agente de interseção")
            for k in sai:
                c.deleteFeature(int(k[1:]))
            for k, at in muda_at:
                f = c.getFeature(int(k[1:]))
                for a in ("nome", "tipo", "material_construcao", "modal_uso", "nr_faixas", "nr_pistas", "posicao_pista", "situacao_fisica"):
                    if limpo(f[a]) != at[a]:
                        c.changeAttributeValue(int(k[1:]), nomes.index(a), NULL if at[a] is None else at[a])
                cont[f"{n}: alteradas"] += 1
            ok = c.addFeatures([self._nova_feicao(c, self._geom(p, t, c), at) for p, at in novos]) if novos else True
            cont[f"{n}: novas"] += len(novos)
            cont[f"{n}: apagadas"] += len(sai)
            c.endEditCommand()
            if not ok:
                return dict(erro=f"O QGIS recusou feições em {n}.")
        for o in muda.values():
            o.update(mudou=False, db=o["db"] or dict(novo=1), gravada=dict(tipo=o["tipo"], linha=o["linha"]))
        self.est["apaga"] = []
        fim = self.finalizar()
        self._poe_duvidas()
        if salvar:
            for n in dict.fromkeys(list(camadas) + [VIA, FER, HID, ELE, self.par["camadas"]["agua"]]):
                c = self._id_camada(n)
                if c is not None and c.isEditable() and not c.commitChanges():
                    return dict(erro=f"Falha ao salvar {n}.", detalhe=c.commitErrors())
        self._prepara(True)
        self._guardar("gravar", obras=len(ob), salvo=salvar, pendencias=pend)
        return dict(obras=len(ob), o_que_mudou={k: n for k, n in cont.items() if n}, salvo=salvar, pendencias=pend, para_o_revisor=rev, dsgtools=fim, conferencia=self.conferir(), relatorio=self._conta_ao_revisor(self.relatorio()["arquivo"]))

    def _no_comum(self, M, grupos):
        """Mesmo vértice, bit a bit, nas linhas dos dois grupos [(letra, códigos)] onde elas se cruzam."""
        (a, ka), (b, kb) = grupos
        for i in ka:
            for j in kb:
                x, y = M[a].v.get(i), M[b].v.get(j)
                if not x or not y:
                    continue
                g = linha(x["pts"]).intersection(linha(y["pts"]))
                for q in g.asGeometryCollection() if g.isMultipart() else [g]:
                    if q.isEmpty() or q.type().value != 0:
                        continue
                    p = (q.asPoint().x(), q.asPoint().y())
                    v = next((tuple(z) for l in (x["pts"], y["pts"]) for z in l if math.dist(z, p) < .02), p)
                    M[a].vertice([i], v)
                    M[b].vertice([j], v)

    def conferir(self):
        """Relê o banco e confere com o trabalho e com as regras oficiais: cruzamento com água sem obra, ponta de obra solta e nó sem vértice comum."""
        self._prepara(True)
        ob = self.est["ob"]
        no = [o for o in ob.values() if o["db"] and not o["mudou"]]
        sem = [f"X{k}" for k, x in self.est["cz"].items() if x["t"] == "A" and not [r for r in self._resolve(x, k) if r != "fora" and (r[0] != "O" or ob[r[1:]]["db"])]]
        soltas, no_fim = [], []
        for m, campo, normal, valor in (("R", "tipo_elemento_viario", (97, 9999, None), None), ("F", "tipo_elemento_viario", (97, 9999, None), None), ("H", "em_galeria_bueiro", (2, None), 1)):
            pontas = [(p, inteiro(v["at"].get(campo))) for v in self.L[m].values() for p in (v["pts"][0], v["pts"][-1])]
            ks = {k for o in no for k in o["db"].get("via" if m != "H" else "hid", [])}
            for k in ks:
                v = self.L[m].get(k)
                for p in (v["pts"][0], v["pts"][-1]) if v else []:
                    if self._borda(p) > 1 and not any(z in normal and math.dist(p, q) < .01 for q, z in pontas):
                        (no_fim if sum(math.dist(p, q) < .01 for q, _ in pontas) == 1 else soltas).append(r1(p))  # a própria linha acaba ali
        nos = 0
        for m in "RF":
            for v in self.L[m].values():
                for h in self._perto("H", v["g"]):
                    g = v["g"].intersection(h["g"])
                    for q in g.asGeometryCollection() if g.isMultipart() else [g]:
                        if q.type().value == 0:
                            z = (q.asPoint().x(), q.asPoint().y())
                            if self._dentro(z) and not all(any(math.dist(z, w) < .002 for w in l["pts"]) for l in (v, h)):
                                nos += 1
        out = dict(no_trabalho=len(ob), no_banco=len(no), cruzamento_com_agua_sem_obra=sem, pontas_soltas=soltas, obra_na_ponta_da_linha=no_fim, cruzamento_sem_vertice_comum=nos)
        out["ok"] = len(no) == len(ob) and not soltas and not [k for k in sem if not self.est["cz"][k[1:]]["fora"]]
        return out

    # ==================================================== rotinas finais do DSGTools
    def finalizar(self):
        """Roda na área de trabalho as duas rotinas do DSGTools e corrige o que elas apontam: geometria inválida (vértice duplicado, laço) e vértice não compartilhado. gravar() já chama; rode de novo se alguém mexeu nas linhas depois.

        Trabalha em edição, sobre as feições que tocam a área. A forma não muda de modo visível: tira vértice repetido e laço ou bico com menos de 5 m², apaga linha sem comprimento e põe o vértice comum onde as linhas já se cruzam (até 2 cm).
        """
        from qgis.core import QgsApplication
        reg = QgsApplication.processingRegistry()
        if any(reg.algorithmById(a) is None for a in (INVALIDAS, VERTICES, BORDAS)):
            r = dict(erro="O DSGTools não está instalado ou ativo neste QGIS. As duas rotinas finais são obrigatórias: instale o complemento e chame finalizar().")
        else:
            try:
                r = self._finaliza()
            except Exception as x:
                r = dict(erro=f"O DSGTools parou: {(str(x).strip().splitlines() or [type(x).__name__])[-1][:300]}")
        self.est["dsgtools"] = r
        self._prepara(True)
        self._guardar("finalizar", **r)
        return r

    def _finaliza(self):
        import processing
        a = self._area()
        cs, antes = [], {}
        for n in (VIA, FER, HID, ELE, self.par["camadas"]["agua"]):
            c = self._id_camada(n)
            if c is None:
                continue
            t = self._tr(self.est["crs"], c.crs())
            g = QgsGeometry(a)
            g.transform(t)
            antes[c.id()] = (c, c.selectedFeatureIds())
            cs.append((c, g))

        def seleciona():
            for c, g in cs:
                c.selectByIds([f.id() for f in c.getFeatures(QgsFeatureRequest().setFilterRect(g.boundingBox())) if f.hasGeometry() and f.geometry().intersects(g)])

        def invalidas():
            tem = {}
            for c, _ in cs:
                if c.selectedFeatureCount():
                    fl = processing.run(INVALIDAS, dict(INPUT=c, SELECTED=True, IGNORE_CLOSED=False, TYPE=False, FLAGS="memory:"))["FLAGS"]
                    fids = set()
                    for f in fl.getFeatures():
                        if str(f["featid"]).lstrip("-").isdigit():
                            fids.add(int(f["featid"]))
                        else:  # feição nova, ainda não salva: a rotina não sabe o código dela, então procura pelo lugar
                            r = f.geometry().boundingBox().buffered(1e-7 if c.crs().isGeographic() else .01)
                            fids |= {x.id() for x in c.getFeatures(QgsFeatureRequest().setFilterRect(r)) if x.id() < 0}
                    if fl.featureCount():
                        tem[c.id()] = fl.featureCount(), fids
            return tem

        def soltos():
            ls = [c for c, _ in cs if c.selectedFeatureCount() and c.geometryType() == Qgis.GeometryType.Line]
            ps = [c for c, _ in cs if c.selectedFeatureCount() and c.geometryType() == Qgis.GeometryType.Polygon]
            if not ls + ps:
                return []
            fl = processing.run(VERTICES, dict(INPUT_POINTS=[], INPUT_LINES=ls, INPUT_POLYGONS=ps, SELECTED=True, FLAGS="memory:"))["FLAGS"]
            copias = [c.materialize(QgsFeatureRequest().setFilterFids(c.selectedFeatureIds())) for c in ls + ps]  # a rotina das bordas não aceita só as selecionadas
            for x in copias:
                QgsProject.instance().addMapLayer(x, False)
            try:
                fb = processing.run(BORDAS, dict(INPUT_LINES=copias[:len(ls)], INPUT_POLYGONS=copias[len(ls):], SELECTED=False, SEARCH_RADIUS=.01 / 111000 if copias[0].crs().isGeographic() else .01, FLAGS="memory:"))["FLAGS"]
            finally:
                QgsProject.instance().removeMapLayers([x.id() for x in copias])
            out, ja = [], set()
            for l in (fl, fb):
                t = self._tr(l.crs(), self.est["crs"])
                for f in l.getFeatures():
                    q = f.geometry().centroid().asPoint()
                    z = t.transform(q)
                    if (q.x(), q.y()) not in ja and (self._dentro((z.x(), z.y())) or self._borda((z.x(), z.y())) < .1):
                        ja.add((q.x(), q.y()))
                        out.append((q, l.crs()))
            return out
        def corrige(tem):
            """Primeiro o conserto miúdo, que não cria feição; se não bastou, o do próprio DSGTools."""
            for i, (_, fids) in tem.items():
                c, nomes = antes[i][0], antes[i][0].fields().names()
                metro = 1 / 111000 if c.crs().isGeographic() else 1.0
                if not c.isEditable() and not c.startEditing():
                    raise RuntimeError(f"a camada {c.name()} não aceita edição")
                for fid in fids:
                    velha = c.getFeature(fid).geometry()
                    g = self._conserta(velha, metro)
                    if g is None:
                        c.deleteFeature(fid)
                        apagadas.append(f"{c.name()} {fid}")
                    elif g.asWkb() != velha.asWkb():
                        c.changeGeometry(fid, g)
                    else:
                        ja = {f.id() for f in c.getFeatures(QgsFeatureRequest().setNoAttributes())}
                        c.selectByIds([fid])
                        processing.run(INVALIDAS, dict(INPUT=c, SELECTED=True, IGNORE_CLOSED=False, TYPE=True, FLAGS="memory:"))
                        for f in [f for f in c.getFeatures() if f.id() not in ja]:  # parte separada: feição própria, ou farelo que se joga fora
                            if f.geometry().type() == Qgis.GeometryType.Polygon and f.geometry().area() < FARELO * metro ** 2:
                                c.deleteFeature(f.id())
                                continue
                            u = str(uuid.uuid4())
                            for a in ("id", "geocodigo"):
                                if a in nomes:
                                    c.changeAttributeValue(f.id(), nomes.index(a), u)
        apagadas, ruins, achados, postos, pts = [], None, None, 0, []
        try:
            for _ in range(12):  # cada volta relê tudo: a rotina aponta uma feição por lugar, e um conserto pode mostrar outro
                seleciona()
                tem = invalidas()
                ruins = sum(n for n, _ in tem.values()) if ruins is None else ruins
                if tem:
                    corrige(tem)
                    continue
                pts = soltos()
                achados = len(pts) if achados is None else achados
                feitos = sum(self._poe_vertice(cs, q, crs) for q, crs in pts)
                postos += feitos
                if not feitos:
                    break
            restam = [f"{antes[i][0].name()} {k}" for i, (n, fids) in tem.items() for k in fids or [f"({n} sem código)"]]
        finally:
            for c, ids in antes.values():
                c.selectByIds(ids)
                c.triggerRepaint()
        r = dict(geometrias_invalidas=ruins, invalidas_que_restam=len(restam), feicoes_invalidas=restam, sem_comprimento_apagadas=apagadas)
        if restam:
            return dict(r, erro=f"Há geometria inválida que não se corrige sozinha ({', '.join(restam)}), e a rotina de vértices não compartilhados não roda com ela. Corrija com o operador e chame finalizar().")
        return dict(r, vertices_nao_compartilhados=achados, vertices_postos=postos, nao_compartilhados_que_restam=len(pts), onde_restam=[r1((z.x(), z.y())) for q, crs in pts[:10] for z in [self._tr(crs, self.est["crs"]).transform(q)]],
                    repetidas=sum(processing.run(REPETIDAS, dict(INPUT=c, SELECTED=False, FLAGS="memory:"))["FLAGS"].featureCount() for c, _ in cs if c.geometryType() == Qgis.GeometryType.Line and c.featureCount()))

    @staticmethod
    def _conserta(g, metro):
        """Tira vértice repetido (até 1 mm) e laço ou bico miúdo (até 30 m de volta e menos de 5 m² dentro) de linha ou polígono. None: linha sem comprimento. As pontas da linha não saem do lugar."""
        def area(l):  # em volta do primeiro ponto, para não perder precisão
            o = l[0]
            return sum((a.x() - o.x()) * (b.y() - o.y()) - (b.x() - o.x()) * (a.y() - o.y()) for a, b in zip(l, l[1:])) / 2

        def limpa(l, anel):
            q = [l[0]]
            for p in l[1:]:
                if p.distance(q[-1]) > .001 * metro:
                    q.append(p)
            if len(q) > 1 or anel:
                q[-1] = l[-1]
            i = 0
            while i < len(q) - 3:  # segmento que cruza outro logo adiante: laço ou bico de ida e volta
                volta, corte = 0.0, None
                for j in range(i + 2, len(q) - 1):
                    volta += q[j - 1].distance(q[j])
                    if volta > 30 * metro:
                        break
                    x = QgsGeometry.fromPolylineXY(q[i:i + 2]).intersection(QgsGeometry.fromPolylineXY(q[j:j + 2]))
                    if not x.isEmpty() and x.type() == Qgis.GeometryType.Point and not x.isMultipart():
                        x = x.asPoint()
                        if abs(area([x, *q[i + 1:j + 1], x])) < FARELO * metro ** 2:
                            corte = j, x
                if corte:
                    j, x = corte
                    q[i + 1:j + 1] = [] if min(x.distance(q[i]), x.distance(q[j + 1])) < .001 * metro else [x]
                i += 1
            return q
        if g.constGet().is3D():  # fica para o conserto do DSGTools, que guarda a altitude
            return g
        multi = g.isMultipart()
        if g.type() == Qgis.GeometryType.Line:
            ls = [q for l in (g.asMultiPolyline() if multi else [g.asPolyline()]) for q in [limpa(l, False)] if len(q) > 1 and QgsGeometry.fromPolylineXY(q).length() > .001 * metro]
            if not ls:
                return None
            r = QgsGeometry.fromMultiPolylineXY(ls) if multi else QgsGeometry.fromPolylineXY(ls[0])
        else:
            ps = [[q for a in p for q in [limpa(a, True)] if len(q) > 3] for p in (g.asMultiPolygon() if multi else [g.asPolygon()])]
            ps = [p for p in ps if p]
            if not ps:
                return g
            r = QgsGeometry.fromMultiPolygonXY(ps) if multi else QgsGeometry.fromPolygonXY(ps[0])
        return r

    def _poe_vertice(self, cs, q, crs):
        """Põe o mesmo vértice, bit a bit, em todo segmento que passa a até 2 cm do ponto. Vértice que já existe ali vai para o mesmo lugar. Devolve quantas feições mudaram."""
        perto, com = [], None
        for c, _ in cs:
            p = QgsPointXY(self._tr(crs, c.crs()).transform(q)) if crs != c.crs() else QgsPointXY(q)
            tol = .02 / 111000 if c.crs().isGeographic() else .02
            for f in c.getFeatures(QgsFeatureRequest().setFilterRect(QgsRectangle(p.x() - tol, p.y() - tol, p.x() + tol, p.y() + tol))):
                g = QgsGeometry(f.geometry())
                if g.distance(QgsGeometry.fromPointXY(p)) <= tol:
                    vs = [QgsPointXY(v) for v in g.vertices()]
                    perto.append((c, f.id(), g, p, tol, vs))
                    com = com or next(((c, v) for v in vs if v.distance(p) <= tol), None)  # se alguém já tem vértice ali, é ele que vale
        n = 0
        for c, fid, g, p, tol, vs in perto:
            w = p if com is None else com[1] if com[0].crs() == c.crs() else QgsPointXY(self._tr(com[0].crs(), c.crs()).transform(com[1]))
            mudou = False
            for i in range(len(vs) - 1, -1, -1):  # do fim para o começo, para o número dos vértices não mudar
                if vs[i].distance(p) <= tol:
                    if (vs[i].x(), vs[i].y()) != (w.x(), w.y()):
                        mudou = g.moveVertex(w.x(), w.y(), i) or mudou
                elif i and g.adjacentVertices(i)[0] == i - 1 and vs[i - 1].distance(p) > tol and QgsGeometry.fromPolylineXY(vs[i - 1:i + 1]).distance(QgsGeometry.fromPointXY(p)) <= tol:
                    mudou = g.insertVertex(w.x(), w.y(), i) or mudou
            if mudou and (c.isEditable() or c.startEditing()) and c.changeGeometry(fid, g):
                n += 1
        return n

    def _texto_dsgtools(self):
        r = self.est["dsgtools"]
        if not r:
            return ["**Não rodaram.** Chame gravar() ou finalizar()."]
        if "erro" in r:
            return [f"**Não terminaram.** {r['erro']}"]
        return [f"- Geometrias inválidas: {r['geometrias_invalidas']} apontadas, {r['invalidas_que_restam']} depois da correção{': ' + ', '.join(r['feicoes_invalidas']) if r['feicoes_invalidas'] else ''}." + (f" Linhas sem comprimento, apagadas: {', '.join(r['sem_comprimento_apagadas'])}." if r['sem_comprimento_apagadas'] else ""),
                f"- Vértices não compartilhados: {r['vertices_nao_compartilhados']} apontados, {r['nao_compartilhados_que_restam']} depois da correção; {r['vertices_postos']} feições receberam vértice.",
                f"- Linhas repetidas: {r['repetidas']}."]

    # ============================================================= corretor
    def carregar_do_destino(self):
        """Modo corretor: traz do banco as obras da área, para corrigir com as mesmas ferramentas. O que você não tocar não muda no banco."""
        self.est["so_flags"] = True
        self._antes()
        self.est.update(ob={}, prox=1, apaga=[], justificados=[], fora=[], cz={})
        self._prepara(True)
        for k, x in self.est["cz"].items():
            x["visto"] = bool(self._resolve(x, k))
        for k, o in self.est["ob"].items():
            o["x"] = [i for i, x in self.est["cz"].items() if self._cobre(o, x)]
        self._guardar("carregar_do_destino", obras=len(self.est["ob"]))
        return self.situacao()

    def flags(self):
        """Modo corretor: apontamentos do revisor ainda abertos, com a posição para ver(), o cruzamento e a obra mais próximos."""
        self._prepara()
        out = []
        for s in "pla":
            for c in QgsProject.instance().mapLayersByName(f"aux_revisao_{s}"):
                t = self._tr(c.crs(), self.est["crs"])
                for x in c.getFeatures():
                    if limpo(x["corrigido"]) in (1, True) or not x.hasGeometry():
                        continue
                    g = QgsGeometry(x.geometry())
                    g.transform(t)
                    q = (g.pointOnSurface() if s != "l" else g.interpolate(g.length() / 2)).asPoint()
                    q = (q.x(), q.y())
                    d = sorted([(round(math.dist(q, z["p"]), 1), f"X{k}") for k, z in self.est["cz"].items()] + [(round((linha(o["linha"]) if len(o["linha"]) > 1 else ponto(o["linha"][0])).distance(ponto(q)), 1), f"O{k} {NOMES[o['tipo']]}") for k, o in self.est["ob"].items()])[:3]
                    out.append(dict(camada=c.name(), fid=x.id(), descricao=limpo(x["descricao"]), observacao=limpo(x["observacao"]), centro=r1(q), perto=[f"{k} a {dec(m)} m" for m, k in d if m < 60]))
        return dict(abertos=len(out), flags=out)

    def fechar_flag(self, camada, fid, justificativa):
        """Marca o apontamento como corrigido e escreve o que foi feito. Fica em edição, sem salvar."""
        c = self._camada(camada)
        if not c.isEditable():
            c.startEditing()
        i = c.fields().indexOf("corrigido")
        c.changeAttributeValue(fid, i, True if c.fields()[i].type() == QMetaType.Type.Bool else 1)
        return dict(fechado=c.changeAttributeValue(fid, c.fields().indexOf("justificativa"), justificativa[:255]))

    def limpar(self, camada, fid, motivo):
        """Modo corretor: acerta sobra de obra numa feição que não é obra. Trecho de via ou ferrovia: atributos de elemento viário voltam a "não aplicável". Drenagem: em_galeria_bueiro = Não. infra_elemento_viario_l: só apaga a feição sem geometria. Fica em edição, sem salvar."""
        c = self._camada(camada)
        nome = next((n for n in (VIA, FER, HID, ELE) if (y := self._id_camada(n)) and y.id() == c.id()), None)
        f = c.getFeature(fid)
        if nome is None or not f.isValid() or not motivo:
            return dict(erro="Confira a camada, o fid (está na observacao da flag) e o motivo.")
        if nome == ELE:
            if f.hasGeometry() and not f.geometry().isEmpty():
                return dict(erro="Esta feição tem geometria: carregue as obras com carregar_do_destino() e use excluir().")
            muda = None
        elif nome == HID:
            if inteiro(limpo(f["em_galeria_bueiro"])) == 1:
                return dict(erro="Este trecho está em galeria: carregue com carregar_do_destino() e use excluir() ou bueiro().")
            muda = dict(em_galeria_bueiro=2)
        else:
            if inteiro(limpo(f["tipo_elemento_viario"])) not in (97, 9999, None):
                return dict(erro="Este trecho é uma obra: carregue com carregar_do_destino() e use excluir() ou identificar().")
            muda = VAZIO_VIA
        if not c.isEditable() and not c.startEditing():
            return dict(erro=f"A camada {c.name()} não aceita edição.")
        c.beginEditCommand("Agente de interseção: limpar")
        antes = {}
        if muda is None:
            c.deleteFeature(fid)
        else:
            for a, z in muda.items():
                i = c.fields().indexOf(a)
                if i >= 0 and limpo(f[a]) != z:
                    antes[a] = limpo(f[a])
                    c.changeAttributeValue(fid, i, z)
        c.endEditCommand()
        self._guardar("limpar", camada=nome, fid=fid, antes=antes, motivo=motivo)
        return dict(apagada=True) if muda is None else dict(antes=antes, depois={a: muda[a] for a in antes})

    def ligar(self, camada, fid, motivo, ate_m=5.0):
        """Modo corretor: leva a ponta solta de uma via, ferrovia ou drenagem até a ponta da linha vizinha da mesma camada, se ela está a até ate_m metros. Use antes de carregar_do_destino(). Fica em edição, sem salvar."""
        c = self._camada(camada)
        nome = next((n for n in (VIA, FER, HID) if (y := self._id_camada(n)) and y.id() == c.id()), None)
        self._prepara(True)
        k = f"{dict([(VIA, 'R'), (FER, 'F'), (HID, 'H')]).get(nome)}{fid}"
        x = self.L[k[0]].get(k) if nome else None
        if not x or not motivo:
            return dict(erro="Confira a camada, o fid (está na observacao da flag) e o motivo.")
        if x["partes"] > 1:
            return dict(erro="A feição tem mais de uma parte: separe-a antes no QGIS.")
        outras, feitas = [v for j, v in self.L[k[0]].items() if j != k], []
        g = c.getFeature(fid).geometry()
        n = len([1 for _ in g.vertices()])
        for i, p in ((0, x["pts"][0]), (n - 1, x["pts"][-1])):
            if any(v["g"].distance(ponto(p)) < .05 for v in outras):
                continue
            d = min(((math.dist(p, q), q) for v in outras for q in (v["pts"][0], v["pts"][-1])), default=(9e9, None))
            if d[0] <= ate_m:
                q = self.orig[tuple(d[1])]
                g.moveVertex(q[0], q[1], i)
                feitas.append(round(d[0], 2))
        if not feitas:
            return dict(erro=f"Nenhuma ponta solta com vizinha a até {dec(ate_m)} m.")
        if not c.isEditable() and not c.startEditing():
            return dict(erro=f"A camada {c.name()} não aceita edição.")
        c.beginEditCommand("Agente de interseção: ligar")
        c.changeGeometry(fid, g)
        c.endEditCommand()
        self._guardar("ligar", camada=nome, fid=fid, metros=feitas, motivo=motivo)
        return dict(levadas_m=feitas, agora="rode carregar_do_destino() antes de mexer nas obras")

    # ============================================================ relatório
    def tabela_atributos(self):
        """Por camada e atributo: quantas preenchidas, valores e de onde vieram."""
        por, out = collections.defaultdict(list), []
        for o in self.est["ob"].values():
            for cam, at in self._finais(o):
                por[cam].append((o, at))
        de = dict(tipo="tipo", tipo_elemento_viario="tipo", nome="nome", nome_elemento_viario="nome", material_construcao="material", material_construcao_elemento_viario="material")
        for cam in (VIA, FER, ELE, HID, NIV):
            l = por.get(cam, [])
            dom = {a["nome"]: a.get("valores") for a in self._atributos(cam)} if cam != NIV else {}
            for a in l[0][1] if l else []:
                v = [(o, at[a]) for o, at in l if at.get(a) is not None]
                val = collections.Counter((dom.get(a) or {}).get(str(z), str(z)) for _, z in v)
                fon = collections.Counter(re.sub(r" (way|node|relation) \d+$", "", str(o["de"].get(de[a]) or ("banco" if o["origem"] == "banco" else "valor inicial"))) if a in de else "da própria via" if a.startswith(("nr_", "posicao_pista")) and o["tipo"] != BUEIRO else "valor inicial" if a in INICIAL else "regra do tipo" for o, _ in v)
                out.append(dict(camada=cam, atributo=a, preenchidas=len(v), vazias=len(l) - len(v), valores=", ".join(f"{x} ({q})" for x, q in val.most_common(8)) or "-", fontes=", ".join(f"{x}: {q}" for x, q in fon.most_common()) or "-"))
        return out

    def ficha(self):
        """As obras, uma a uma: é a tabela para mostrar ao operador."""
        self._prepara()
        out = []
        for k, o in self.est["ob"].items():
            xs = [i for i, x in self.est["cz"].items() if i in o["x"] or self._cobre(o, x)]
            n = comprimento(o["linha"]) if len(o["linha"]) > 1 else None
            mat = next(a for a in self._atributos(ELE) if a["nome"] == "material_construcao")["valores"]
            out.append(dict(id=f"O{k}", tipo=f"{o['tipo'] or '-'} {NOMES[o['tipo']]}", onde=self._quem(self.est["cz"][xs[0]]) if xs else "sem água mapeada", comprimento_m=n and round(n, 1), nome=o["at"].get("nome"),
                            material=None if o["tipo"] == NIVEL else mat.get(str(o["at"].get("material"))), fonte=o["de"].get("tipo") or o["origem"], camadas=[c for c, _ in self._finais(o)], centro=r1(o["linha"][len(o["linha"]) // 2])))
        return out

    def resumo(self):
        """Medidas para o relato."""
        self._prepara()
        km2, h = self._area().area() / 1e6, [datetime.datetime.fromisoformat(x["hora"]) for x in self.est["registro"] if x.get("hora")]
        pausa = sum((b - c).total_seconds() for c, b in zip(h, h[1:]) if (b - c).total_seconds() > 900)
        tempo = (h[-1] - h[0]).total_seconds() - pausa if len(h) > 1 else 0
        cz, ob = self.est["cz"], self.est["ob"]
        certo = [(k, x) for k, x in cz.items() if x["t"] == "A" and x["med"] and any(r[0] == "O" for r in self._resolve(x, k))]
        ig = sum(any(familia(ob[r[1:]]["tipo"]) == familia(x["med"]["sugere"]) for r in self._resolve(x, k) if r[0] == "O") for k, x in certo if x["med"]["sugere"])
        return dict(area_km2=round(km2, 2), cruzamentos=dict(collections.Counter(self._classe_cz(x) for x in cz.values())), obras=dict(collections.Counter(NOMES[o["tipo"]] for o in ob.values())), com_nome=sum(bool(o["at"].get("nome")) for o in ob.values()),
                    sem_obra=dict(collections.Counter(x["fora"] for x in cz.values() if x["fora"])), de_outra_subfase=sum((self._resolve(x, k) or [""])[0].startswith("outra") for k, x in cz.items()),
                    sugestao_confirmada=f"{ig} de {len(certo)}", minutos=round(tempo / 60, 1), minutos_por_km2=round(tempo / 60 / km2, 2) if km2 else None)

    def relatorio(self):
        """relatorio.md na pasta de trabalho."""
        v, r, p = self.validar(False), self.resumo(), self.prerequisitos()
        cz = self.est["cz"]
        t = ["# Relatório da interseção de hidrografia com transporte", "", f'Modelo: {self.modelo["modelo"]} {self.modelo["versao"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}. Área: {dec(r["area_km2"], 2)} km².',
             "", self._texto_imagem() + " A posição e o comprimento das obras são os desta imagem e das linhas do banco.", "", "## Pré-requisitos", ""] + [f"- {k}: {p[k] or 'não estava aberta'}." for k in ("via", "ferrovia", "drenagem", "agua")] + [f'- Fontes: {", ".join(self.est["fontes_lidas"]) or "nenhuma"}.', "", "## Resultado", "", "| Cruzamento | Quantos |", "|---|---|"]
        t += [f"| {k} | {n} |" for k, n in r["cruzamentos"].items()] + ["", "| Obra | Quantas |", "|---|---|"] + [f"| {k} | {n} |" for k, n in r["obras"].items()]
        t += ["", f'- Resolvidos por viaduto, túnel ou passagem de outra subfase: {r["de_outra_subfase"]}.', f'- A sugestão do programa foi confirmada em {r["sugestao_confirmada"]} cruzamentos com água.',
              f'- Tempo do primeiro ao último passo, sem pausas de mais de 15 minutos: {dec(r["minutos"])} min para {dec(r["area_km2"], 2)} km².', "", "## Obras", "", "| Id | Tipo | Onde | Comprimento (m) | Nome | Material | Fonte |", "|---|---|---|---|---|---|---|"]
        t += [f'| {x["id"]} | {x["tipo"]} | {x["onde"]} | {dec(x["comprimento_m"]) if x["comprimento_m"] else "-"} | {x["nome"] or "-"} | {x["material"] or "-"} | {x["fonte"]} |' for x in self.ficha()]
        t += ["", "## Atributos", "", "| Camada | Atributo | Preenchidas | Vazias | Valores | De onde veio |", "|---|---|---|---|---|---|"]
        t += [f'| {x["camada"]} | {x["atributo"]} | {x["preenchidas"]} | {x["vazias"]} | {x["valores"]} | {x["fontes"]} |' for x in self.tabela_atributos()]
        t += ["", "## Fontes em desacordo", "", "Prioridade dos atributos: dado oficial, depois carta antiga do Exército, depois dado não oficial.", ""]
        t += [f'- O{d["k"]}, {d["atributo"]}: ficou {d["vale"] or "vazio"}, de {d["de"]}; {d["fonte"]} traz {d["outra"]}.' for d in self._desacordos()] or ["Nenhuma."]
        t += self._texto_osm()
        t += ["", "## O que ficou de fora", ""] + ([f'- X{k}, {self._quem(x)}, em {r1(x["p"])}: {x["fora"]}.' for k, x in cz.items() if x["fora"]] + [f'- {x["o"]} em {x["p"]}, excluída: {x["motivo"]}.' for x in self.est["fora"]]
                                                   + [f'- Fonte F{k}, {x["fonte"]} {x["ref"]}, {NOMES[x["tipo"]]}: {x["sit"]}.' for k, x in self.est["fontes"].items() if x["sit"]] or ["Nada."])
        t += ["", "## Validação", "", f'Erros: {v["erros"]}. A confirmar: {v["incomuns"]}.', ""] + [f'- {x["tipo"]}: {x["descricao"]} ({x["id"]}, {x["centro"]})' for x in v["exemplos"]] + [f'- Justificado, O{x["id"]}, {x["tipo"]}: {x["motivo"]}' for x in self.est["justificados"]]
        t += ["", "## Rotinas finais do DSGTools", ""] + self._texto_dsgtools()
        t += ["", "## Passos", ""] + [f'- {x.get("hora", "")} {x["acao"]}: ' + ", ".join(f"{k}={str(z)[:120]}" for k, z in x.items() if k not in ("hora", "acao")) for x in self.est["registro"]]
        with open(self._arq("relatorio.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return dict(arquivo=self._arq("relatorio.md"), erros=v["erros"])

    def _mostra(self):
        """Espelho do trabalho, para o operador acompanhar na tela."""
        if not self.est["crs"]:
            return
        cs = ["id", "tipo", "nome"]
        l = [(k, o) for k, o in self.est["ob"].items()]
        self._memoria("Interseção: obras", "LineString", self.est["crs"], cs, [(linha(o["linha"]), [f"O{k}", NOMES[o["tipo"]], o["at"].get("nome")]) for k, o in l if len(o["linha"]) > 1], "#ff2fd0", 1.0)
        self._memoria("Interseção: cruzamentos", "Point", self.est["crs"], ["id", "o_que", "situacao"], [(ponto(x["p"]), [f"X{k}", self._classe_cz(x), x["fora"] or ("visto" if x["visto"] else "por ver")]) for k, x in self.est["cz"].items()], "#ffe600", 2.2)
