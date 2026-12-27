# -*- coding: utf-8 -*-
"""Imagem e fontes: que imagem serve para produção, que fonte manda em cada atributo e o que é só consulta.

Ordem dos atributos: 1 dados oficiais (DNIT, ANTT, IBGE, ANA), 2 cartas antigas do Exército, 3 dados não oficiais (OpenStreetMap e outros).
A geometria é a da imagem em uso. Do OpenStreetMap nenhuma linha entra no banco, nem ajustada.
"""
import math
import os
import re
import urllib.parse

from qgis.core import QgsProject, QgsRasterLayer

PUBLICAS = re.compile(r"google|gstatic|virtualearth|\bbing\b|arcgisonline|mapbox|maptiler|openstreetmap|\btile\.osm", re.I)
OSM = re.compile(r"openstreetmap|geofabrik|overpass|(^|[^a-z])osm([^a-z]|$)", re.I)
OFICIAL = re.compile(r"\b(dnit|antt|ibge|ana|inde|snv|oficial|lei|decreto)\b", re.I)
CARTA = re.compile(r"\b(carta|cartas|dsg|bdgex|ex[ée]rcito)\b", re.I)
VISUAL = re.compile(r"\bimagem\b", re.I)


def nivel(fonte):
    """0 visto na imagem ou no banco em correção pelo operador, 1 oficial, 2 carta antiga, 3 não oficial, 9 valor inicial."""
    t = str(fonte or "padrao")
    if OSM.search(t):      # "imagem e OSM": vale a mais fraca, para não passar por oficial nem por visto
        return 3
    if VISUAL.search(t):
        return 0
    if OFICIAL.search(t):
        return 1
    if CARTA.search(t):
        return 2
    return 9 if t in ("padrao", "banco") else 3


def _origem(camada):
    """Endereço da camada, com o conteúdo do XML quando ela é um arquivo que aponta para um servidor."""
    s = urllib.parse.unquote(camada.source())
    arq = s.split("|")[0]
    if os.path.isfile(arq) and os.path.splitext(arq)[1].lower() in (".xml", ".wms", ".vrt") and os.path.getsize(arq) < 200000:
        with open(arq, encoding="utf-8", errors="replace") as f:
            s += " " + f.read()
    return s


def imagem_publica(camada):
    """True se a imagem vem do Google ou de outro mapa de internet que não pode ser usado na produção."""
    return isinstance(camada, QgsRasterLayer) and bool(PUBLICAS.search(_origem(camada) + " " + camada.name()))


def tipo_imagem(camada):
    s = camada.source()
    if camada.providerType() != "wms":
        return "arquivo local"
    return "quadros XYZ" if "type=xyz" in s else "WMTS" if "tileMatrixSet" in s else "WMS"


def candidatas():
    """Imagens do projeto que servem para produção."""
    return [c.name() for c in QgsProject.instance().mapLayers().values() if isinstance(c, QgsRasterLayer) and c.isValid() and not imagem_publica(c)]


def recusa_imagem(camada, teste):
    """Mensagem de erro se a imagem não pode ser usada; None se pode."""
    if imagem_publica(camada) and not teste:
        l = candidatas()
        return (f'"{camada.name()}" é imagem de internet (Google e semelhantes) e não pode ser usada na produção. Peça ao operador a ortoimagem local ou o WMS. '
                + (f"No projeto há: {', '.join(l)}. " if l else "Não há outra imagem no projeto. ") + "Só num teste, com o operador ciente, use teste=True.")
    return None


def e_osm(camada):
    """A camada veio do OpenStreetMap? Pelo nome, pelo endereço ou pelos campos."""
    campos = {f.name().lower() for f in camada.fields()}
    return bool(OSM.search(camada.name()) or OSM.search(_origem(camada)) or campos & {"osm_id", "full_id", "osm_type", "osm_way_id"})


def copiados(pts, nos, tol=0.1):
    """Quantos vértices da linha caem em cima de vértices da consulta. Desenho próprio quase nunca acerta 10 cm."""
    cel = {}
    for q in nos:
        cel.setdefault((int(q[0] // 1), int(q[1] // 1)), []).append(q)
    n = 0
    for p in pts:
        i, j = int(p[0] // 1), int(p[1] // 1)
        n += any(math.dist(p, q) <= tol for a in (-1, 0, 1) for b in (-1, 0, 1) for q in cel.get((i + a, j + b), ()))
    return n


def e_copia(pts, nos):
    """Linha com 3 ou mais vértices, e pelo menos 30% deles, iguais aos da consulta."""
    n = copiados(pts, nos)
    return n >= 3 and n >= 0.3 * len(pts)
