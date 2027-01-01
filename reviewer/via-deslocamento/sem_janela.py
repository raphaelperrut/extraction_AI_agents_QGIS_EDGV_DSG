# -*- coding: utf-8 -*-
"""Roda o agente no Python do QGIS, sem abrir o QGIS e sem MCP.

    python sem_janela.py testar                                   confere a instalação, mede o tempo e a memória
    python sem_janela.py abrir --projeto carta.qgz                abre a sessão com as camadas do projeto
    python sem_janela.py abrir --camada banco.gpkg --camada imagem.tif
    python sem_janela.py rodar passo.py                           roda o código na sessão ("-" lê da entrada)
    python sem_janela.py esperar                                  espera o que ainda está rodando
    python sem_janela.py ver                                      abre no QGIS uma cópia do banco, só para inspecionar
    python sem_janela.py fechar                                   encerra (--descartar joga fora o que não foi salvo; --forcar mata)
    python sem_janela.py blocos ...                               divide a área em blocos e roda vários ao mesmo tempo, nunca vizinhos (blocos.py)

Opções: --pasta <sessão> (padrão: ./sessao_qgis), --espera <segundos> (padrão: 100), --banco <gpkg>, --so-atualizar e --estilo-dsg (em ver).
Variáveis de ambiente, se a busca automática falhar: QGIS_PYTHON (python-qgis.bat), DSGTOOLS_DIR (pasta que contém DsgTools).

A sessão é um processo só: camadas e variáveis continuam de uma chamada para a outra. A conversa é por arquivos na pasta,
sem porta de rede. Este arquivo é igual em todos os agentes; qualquer Python 3.8 ou mais novo serve para chamá-lo. No Windows,
sem_janela.bat acha o Python do QGIS sozinho e aceita os mesmos comandos.
No máximo 12 sessões ao mesmo tempo no computador; da segunda em diante, só abre se sobrar memória (--forcar passa por cima).
"""
import argparse
import ast
import glob
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback

AQUI = os.path.dirname(os.path.abspath(__file__))
WIN = os.name == "nt"
LIMITE = 6000            # caracteres que a chamada devolve; o resto fica no arquivo
CORES = ("#ff2d2d", "#ffd400", "#00e5ff", "#ff8c00", "#7cff00", "#c77dff", "#ffffff", "#ff9ecb", "#3d8bff", "#00c48c", "#c8a26b", "#b0b0b0")
OCIOSA = 2 * 3600        # sessão parada e sem nada por salvar se encerra sozinha
SESSOES = 12             # quantas podem ficar abertas ao mesmo tempo
SOBRA_MB = 1024          # memória que tem de restar no computador depois de abrir mais uma
TIPICA_MB = 1000         # quanto se espera de uma sessão, antes de haver medida
REGISTRO = os.path.join(tempfile.gettempdir(), "sem_janela_sessoes")


# ================================================================ quem chama
def _versao(caminho):
    n = [int(x) for x in re.findall(r"\d+", os.path.basename(os.path.dirname(os.path.dirname(caminho))))]
    return (n + [0, 0, 0])[:3]


def achar_python():
    if os.environ.get("QGIS_PYTHON"):
        return os.environ["QGIS_PYTHON"]
    if WIN:
        raizes = [os.path.join(os.environ.get(v, ""), s) for v in ("ProgramFiles", "ProgramW6432", "LOCALAPPDATA") for s in ("QGIS*", os.path.join("Programs", "QGIS*"), os.path.join("Programs", "OSGeo4W*"))]
        raizes += [r"C:\OSGeo4W*", r"C:\QGIS*", r"D:\QGIS*", r"D:\OSGeo4W*"]
        l = {p for r in raizes for p in glob.glob(os.path.join(r, "bin", "python-qgis*.bat"))}
        return max(l, key=lambda p: (_versao(p), "ltr" not in p, "dev" not in p)) if l else None
    for p in [sys.executable, shutil.which("python3")] + sorted(glob.glob("/Applications/QGIS*.app/Contents/MacOS/bin/python3"), reverse=True) + ["/usr/bin/python3"]:
        if p and os.path.exists(p) and subprocess.run([p, "-c", "import qgis.core"], capture_output=True).returncode == 0:
            return p
    return None


def _vivo(pid):
    if not pid:
        return False
    if WIN:
        import ctypes
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x1000, False, int(pid))
        if not h:
            return False
        c = ctypes.c_ulong()
        k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(c))
        k.CloseHandle(ctypes.c_void_p(h))
        return c.value == 259
    try:
        os.kill(int(pid), 0)
    except OSError:
        return False
    try:                                                   # filho encerrado que ninguém recolheu ainda aparece na lista
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


def _le(arq, padrao=None):
    try:
        with open(arq, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return padrao


def _grava(arq, d):
    with open(arq + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    for _ in range(20):                                    # no Windows, quem está lendo impede a troca por um instante
        try:
            return os.replace(arq + ".tmp", arq)
        except PermissionError:
            time.sleep(0.05)


def memoria_livre():
    """MB que o computador ainda tem, ou None."""
    try:
        if WIN:
            import ctypes

            class Estado(ctypes.Structure):
                _fields_ = [("tam", ctypes.c_ulong), ("uso", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in ("total", "livre", "pt", "pl", "vt", "vl", "x")]
            e = Estado()
            e.tam = ctypes.sizeof(e)
            return e.livre // 2 ** 20 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(e)) else None
        with open("/proc/meminfo") as f:
            return int(re.search(r"MemAvailable:\s+(\d+)", f.read()).group(1)) // 1024
    except Exception:
        return None


def memoria_minha():
    """(uso agora, pico) deste processo, em MB."""
    try:
        if WIN:
            import ctypes

            class Conta(ctypes.Structure):
                _fields_ = [("tam", ctypes.c_ulong), ("falhas", ctypes.c_ulong)] + [(n, ctypes.c_size_t) for n in ("pico", "uso", "a", "b", "c", "d", "pag", "pico_pag")]
            e, k = Conta(), ctypes.windll.kernel32
            e.tam = ctypes.sizeof(e)
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.K32GetProcessMemoryInfo(ctypes.c_void_p(k.GetCurrentProcess()), ctypes.byref(e), e.tam)
            return e.uso // 2 ** 20, e.pico // 2 ** 20
        with open("/proc/self/status") as f:
            x = f.read()
        return tuple(int(re.search(n + r":\s+(\d+)", x).group(1)) // 1024 for n in ("VmRSS", "VmHWM"))
    except Exception:
        return 0, 0


def _sessoes(menos=None):
    """As sessões abertas neste computador, de qualquer agente."""
    out = {}
    for a in glob.glob(os.path.join(REGISTRO, "*.json")):
        d = _le(a, {})
        if _vivo(d.get("pid")):
            if d.get("pasta") != menos and d.get("uso_mb", 0) >= out.get(d["pasta"], {}).get("uso_mb", 0):
                out[d["pasta"]] = d
        else:
            try:                                           # outra abertura pode apagar o mesmo registro neste instante
                if d or time.time() - os.path.getmtime(a) > 60:
                    os.remove(a)
            except OSError:
                pass
    return list(out.values())


def _cabe(pasta, forcar):
    """Diz por que esta sessão não deve abrir agora, ou None."""
    l, livre = _sessoes(pasta), memoria_livre()
    if len(l) >= SESSOES:
        return f"Já há {len(l)} sessões abertas ({', '.join(d['pasta'] for d in l)}); o limite é {SESSOES}. Espere uma fechar."
    if livre is None:
        return None
    precisa = max([d.get("pico_mb", 0) for d in l] + [TIPICA_MB])
    # as já abertas ainda podem crescer até o pico esperado
    falta = sum(max(0, precisa - d.get("uso_mb", 0)) for d in l)
    if l and livre - falta - precisa < SOBRA_MB and not forcar:
        return (f"MEMÓRIA INSUFICIENTE para mais uma sessão ({len(l)} já aberta(s)): {livre} MB livres, cada sessão chega a {precisa} MB e devem sobrar {SOBRA_MB} MB. "
                "Feche o QGIS, o navegador ou outros programas, ou siga com menos blocos ao mesmo tempo. --forcar abre assim mesmo.")
    if not l and livre - precisa < SOBRA_MB / 2:
        print(f"AVISO: só {livre} MB de memória livres. Pode ficar lento ou cair; feche o que puder.")
    return None


def _fim_do_log(pasta, n=1500):
    try:
        with open(os.path.join(pasta, "sessao.log"), encoding="utf-8", errors="replace") as f:
            return f.read()[-n:]
    except OSError:
        return ""


def abrir(pasta, projeto=None, camadas=(), espera=180, forcar=False):
    s = _le(os.path.join(pasta, "sessao.json"), {})
    if _vivo(s.get("pid")):
        print("A sessão já está aberta. Para trocar de projeto, feche antes.")
        return 0
    nao = _cabe(pasta, forcar)
    if nao:
        print(nao)
        return 3
    py = achar_python()
    if not py:
        print("Não achei o Python do QGIS. Defina QGIS_PYTHON com o caminho do python-qgis.bat (pasta bin do QGIS).")
        return 1
    os.makedirs(pasta, exist_ok=True)
    for f in glob.glob(os.path.join(pasta, "pedido_*")) + [os.path.join(pasta, "sessao.json")]:
        if os.path.exists(f):
            os.remove(f)
    for f in ([projeto] if projeto else []) + list(camadas):
        if not os.path.exists(f):
            print("Arquivo não encontrado:", f)
            return 1
    velho = _le(os.path.join(pasta, "abrir.json"), {})
    _grava(os.path.join(pasta, "abrir.json"), dict(usadas=list(camadas) and [os.path.abspath(c) for c in camadas] or velho.get("usadas") or [], projeto=projeto and os.path.abspath(projeto), camadas=[os.path.abspath(c) for c in camadas]))
    amb = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    if not WIN and sys.platform != "darwin" and not amb.get("DISPLAY"):
        amb.setdefault("QT_QPA_PLATFORM", "offscreen")
    t = time.time()
    with open(os.path.join(pasta, "sessao.log"), "w", encoding="utf-8") as log:
        k = dict(creationflags=0x08000000 | 0x00000200) if WIN else dict(start_new_session=True)
        p = subprocess.Popen([py, os.path.abspath(__file__), "servir", "--pasta", pasta], stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=amb, **k)
    os.makedirs(REGISTRO, exist_ok=True)                   # reserva a vaga já, para duas aberturas simultâneas se enxergarem
    if not os.path.exists(os.path.join(REGISTRO, f"{p.pid}.json")):
        _grava(os.path.join(REGISTRO, f"{p.pid}.json"), dict(pid=p.pid, pasta=pasta))
    while time.time() - t < espera:
        s = _le(os.path.join(pasta, "sessao.json"), {})
        if s.get("pronta"):
            print(f'Sessão aberta em {time.time() - t:.1f} s. QGIS {s["qgis"]}. DSGTools: {s["dsgtools"]}. Memória: {s["uso_mb"]} MB; livres no computador: {memoria_livre()} MB.')
            print("Camadas:", ", ".join(s["camadas"][:40]) + (f' e mais {len(s["camadas"]) - 40}' if len(s["camadas"]) > 40 else "") or "nenhuma")
            if s["invalidas"]:
                print("NÃO ABRIRAM:", ", ".join(s["invalidas"]))
            return 0
        if p.poll() is not None:
            break
        time.sleep(0.1)
    print("A sessão não abriu. Fim do registro (sessao.log):\n" + _fim_do_log(pasta))
    return 1


def _mostra(pasta, n, espera):
    base, t = os.path.join(pasta, f"pedido_{n:05d}"), time.time()
    while not os.path.exists(base + ".fim"):
        if not _vivo(_le(os.path.join(pasta, "sessao.json"), {}).get("pid")):
            print("A SESSÃO CAIU. O trabalho da pasta do agente está guardado: abra de novo e continue. Fim do registro:\n" + _fim_do_log(pasta))
            return 1
        if time.time() - t > espera:
            print(f"AINDA RODANDO depois de {espera:.0f} s. Chame: esperar")
            return 2
        time.sleep(0.03)
    r = _le(base + ".fim", {})
    with open(base + ".txt", encoding="utf-8", errors="replace") as f:
        x = f.read()
    if len(x) > LIMITE:
        x = x[:LIMITE - 1500] + f"\n[... {len(x) - LIMITE} caracteres omitidos; tudo em {base}.txt ...]\n" + x[-1500:]
    print(x, end="" if x.endswith("\n") or not x else "\n")
    if r.get("por_salvar"):
        print("NÃO SALVO:", ", ".join(r["por_salvar"]))
    return 0 if r.get("ok") else 1


def _pede(pasta, codigo, espera):
    if not _vivo(_le(os.path.join(pasta, "sessao.json"), {}).get("pid")):
        print("Não há sessão aberta nesta pasta. Chame: abrir")
        return 1
    l = sorted(glob.glob(os.path.join(pasta, "pedido_*.py")))
    n = int(re.findall(r"\d+", os.path.basename(l[-1]))[0]) + 1 if l else 1
    if n > 1 and not os.path.exists(l[-1][:-3] + ".fim"):
        print("A chamada anterior ainda está rodando. Chame: esperar")
        return 2
    arq = os.path.join(pasta, f"pedido_{n:05d}.py")
    with open(arq + ".tmp", "w", encoding="utf-8") as f:
        f.write(codigo)
    os.replace(arq + ".tmp", arq)
    return _mostra(pasta, n, espera)


def fechar(pasta, descartar=False, forcar=False):
    s = _le(os.path.join(pasta, "sessao.json"), {})
    if not _vivo(s.get("pid")):
        print("Não há sessão aberta.")
        return 0
    if forcar:
        subprocess.run(["taskkill", "/PID", str(s["pid"]), "/T", "/F"], capture_output=True) if WIN else os.kill(s["pid"], 9)
        print("Sessão encerrada à força.")
        return 0
    r = _pede(pasta, f"__fechar__({descartar})", 60)
    for _ in range(100):
        if r or not _vivo(s["pid"]):
            break
        time.sleep(0.1)
    return r


def _imagens_dos_blocos(banco):
    """As imagens abertas nas sessões do plano de onde saiu o banco."""
    d, im = os.path.dirname(os.path.abspath(banco)), []
    raiz = next((x for x in (d, os.path.dirname(d)) if os.path.exists(os.path.join(x, "plano.json"))), None)
    for a in glob.glob(os.path.join(glob.escape(raiz), "*", "sessao", "abrir.json")) if raiz else ():
        x = _le(a, {})
        im += [c for c in x.get("usadas") or x.get("camadas") or [] if not c.lower().endswith((".gpkg", ".shp", ".geojson")) and os.path.exists(c) and c not in im]
    return im


def ver(pasta, banco=None, so_atualizar=False, espera=100, camadas=(), dsg=False):
    aberta = _vivo(_le(os.path.join(pasta, "sessao.json"), {}).get("pid"))
    if aberta and camadas:
        print("Com a sessão aberta, --camada não vale: a imagem é a da sessão.")
    r = 0 if aberta else abrir(pasta, None, camadas or (_imagens_dos_blocos(banco) if banco else []))
    r = r or _pede(pasta, f"__inspecao__({(banco and os.path.abspath(banco))!r}, {dsg})", espera)
    qgz = os.path.join(pasta, "inspecao", "inspecao.qgz")
    if not aberta and not r:                               # abriu só para isto: não deixa sessão ocupando memória
        fechar(pasta)
    if r or so_atualizar:
        return r
    if WIN:
        py = achar_python() or ""
        l = [b for b in glob.glob(os.path.join(os.path.dirname(py), "qgis*.bat")) if re.fullmatch(r"qgis(-ltr|-dev|-qt6)?\.bat", os.path.basename(b))]
        subprocess.Popen([l[0], "--project", qgz], creationflags=0x08000000) if l else os.startfile(qgz)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", qgz])
    elif os.environ.get("DISPLAY") and shutil.which("qgis"):
        subprocess.Popen(["qgis", "--project", qgz], start_new_session=True)
    return 0


def testar():
    """Prova curta: abre, desenha, grava, salva, relê e fecha, numa pasta temporária."""
    pasta = os.path.join(tempfile.mkdtemp(prefix="sem_janela_"), "sessão de teste")
    print("Python do QGIS:", achar_python())
    passos, t0 = [], time.time()

    def passo(nome, r):
        passos.append((nome, r == 0))
        return r == 0
    try:
        if passo("abrir a sessão", abrir(pasta)):
            passo("criar e desenhar", _pede(pasta, PROVA_1.replace("PASTA", repr(pasta)), 60))
            passo("editar e salvar", _pede(pasta, PROVA_2, 60))
            t = time.time()
            passo("chamada curta", _pede(pasta, "1 + 1", 60))
            print(f"Tempo de uma chamada curta: {time.time() - t:.2f} s")
            passo("cópia para inspeção", ver(pasta, so_atualizar=True))
            print()
            print(f"Pico de memória da sessão: {_le(os.path.join(pasta, 'sessao.json'), {}).get('pico_mb')} MB. Livres no computador: {memoria_livre()} MB.")
            s = _le(os.path.join(pasta, "sessao.json"), {})
            passos.append(("DSGTools", s.get("dsgtools") == "sim"))
            passo("fechar", fechar(pasta))
    except Exception:
        traceback.print_exc()
        passos.append(("sem erro inesperado", False))
    print()
    for n, ok in passos:
        print(f'  {"ok   " if ok else "FALHA"}  {n}')
    ruins = [n for n, ok in passos if not ok]
    if not ruins:
        print(f"\nFUNCIONOU. Tempo total: {time.time() - t0:.0f} s.")
    elif ruins == ["DSGTools"]:
        print("\nFUNCIONOU, MAS SEM O DSGTOOLS: a conferência final não rodaria. Defina DSGTOOLS_DIR com a pasta de complementos que contém DsgTools.")
    else:
        print(f"\nNÃO FUNCIONOU. Mande estas linhas e o arquivo {os.path.join(pasta, 'sessao.log')}.")
    return 1 if ruins else 0


PROVA_1 = '''
import os
from qgis.core import *
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QColor
banco = os.path.join(PASTA, "prova.gpkg")
m = QgsVectorLayer("LineString?crs=EPSG:4674&field=nome:string", "vias_prova", "memory")
f = QgsFeature(m.fields()); f.setGeometry(QgsGeometry.fromWkt("LineString(-54.6 -20.4, -54.5 -20.5)")); f["nome"] = "Rua São João"
m.dataProvider().addFeatures([f])
o = QgsVectorFileWriter.SaveVectorOptions(); o.driverName = "GPKG"; o.layerName = "vias_prova"
assert QgsVectorFileWriter.writeAsVectorFormatV3(m, banco, QgsProject.instance().transformContext(), o)[0] == 0
c = QgsVectorLayer(banco + "|layername=vias_prova", "vias_prova", "ogr"); QgsProject.instance().addMapLayer(c)
s = QgsMapSettings(); s.setLayers([c]); s.setDestinationCrs(c.crs()); s.setExtent(c.extent()); s.setOutputSize(QSize(300, 300)); s.setBackgroundColor(QColor("white"))
j = QgsMapRendererParallelJob(s); j.start(); j.waitForFinished(); i = j.renderedImage()
assert any(QColor(i.pixel(x, y)) != QColor("white") for x in range(0, 300, 3) for y in range(0, 300, 3)), "a figura saiu em branco"
print("figura desenhada")
'''
PROVA_2 = '''
c.startEditing(); f = QgsFeature(c.fields()); f.setGeometry(QgsGeometry.fromWkt("LineString(-54.6 -20.5, -54.5 -20.4)")); f["nome"] = "Avenida Júlio"
assert c.addFeatures([f]) and c.commitChanges(), c.commitErrors()
assert sorted(x["nome"] for x in QgsVectorLayer(c.source(), "x", "ogr").getFeatures()) == ["Avenida Júlio", "Rua São João"]
print("gravado e relido")
'''


# ================================================================= a sessão
def _perfis():
    """Pastas de perfil do QGIS desta versão, a padrão primeiro."""
    from qgis.core import Qgis
    v = Qgis.QGIS_VERSION_INT // 10000
    if WIN:
        base = os.environ.get("APPDATA", "")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.path.expanduser("~/.local/share")
    out = []
    for raiz in (os.path.join(base, "QGIS", f"QGIS{x}", "profiles") for x in (v, 3)):
        try:
            with open(os.path.join(raiz, "profiles.ini"), encoding="utf-8") as f:
                nome = re.findall(r"^(?:defaultProfile|lastProfile)=(.+)$", f.read(), re.M)
        except OSError:
            nome = []
        for p in [os.path.join(raiz, n.strip()) for n in nome + ["default"]] + sorted(glob.glob(os.path.join(raiz, "*"))):
            if os.path.isdir(p) and p not in out:
                out.append(p)
    return out


def _liga_dsgtools(perfis):
    from qgis.core import QgsApplication
    sys.path.append(os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))
    from processing.core.Processing import Processing
    Processing.initialize()
    for d in [os.environ.get("DSGTOOLS_DIR")] + [os.path.join(p, "python", "plugins") for p in perfis]:
        if d and os.path.isdir(os.path.join(d, "DsgTools")):
            sys.path.append(d)
            try:
                from DsgTools.core.DSGToolsProcessingAlgs.dsgtoolsProcessingAlgorithmProvider import DSGToolsProcessingAlgorithmProvider
                _liga_dsgtools.guarda = DSGToolsProcessingAlgorithmProvider()
                return "sim" if QgsApplication.processingRegistry().addProvider(_liga_dsgtools.guarda) else "não carregou"
            except Exception as x:
                traceback.print_exc()
                return f"não carregou ({type(x).__name__}: {x})"[:200]
    return "não achado"


def _abre_arquivo(arq):
    from qgis.core import QgsProject, QgsProviderRegistry, QgsRasterLayer, QgsVectorLayer
    nome, l = os.path.splitext(os.path.basename(arq))[0], []
    for s in QgsProviderRegistry.instance().querySublayers(arq):
        c = s.toLayer(type(s).LayerOptions(QgsProject.instance().transformContext()))
        if c and c.isValid() and isinstance(c, (QgsRasterLayer, QgsVectorLayer)):
            c.setName(s.name() or nome)
            l.append(c)
    return l


def _arquivo_de(c):
    return os.path.normpath(c.source().split("|")[0]) if c.providerType() == "ogr" and os.path.isfile(c.source().split("|")[0]) else None


def _copia_sqlite(de, para):
    """Cópia íntegra mesmo com o banco aberto; por cima da que o QGIS estiver mostrando."""
    a, b = sqlite3.connect(de, timeout=30), sqlite3.connect(para, timeout=30)
    try:
        a.backup(b)
    finally:
        a.close(), b.close()


def servir(pasta):
    import contextlib
    import faulthandler
    faulthandler.enable()
    from qgis.core import Qgis, QgsApplication, QgsProject, QgsVectorLayer
    perfis = _perfis()
    app = QgsApplication([], False, perfis[0] if perfis else "")
    try:                                                   # proxy, certificados e conexões do perfil do operador
        from qgis.core import QgsNetworkAccessManager, QgsUserProfile
        if perfis:
            QgsUserProfile(perfis[0]).initSettings()
        app.initQgis()
        QgsNetworkAccessManager.instance().setupDefaultProxyAndCache()
    except Exception:
        traceback.print_exc()
        app.initQgis()
    dsg = _liga_dsgtools(perfis)
    P, ped = QgsProject.instance(), _le(os.path.join(pasta, "abrir.json"), {})
    meu, gravados, copiados = os.path.join(pasta, "sessao.qgz"), [], set()
    P.layersAdded.connect(lambda l: [_vigia(c) for c in l])

    def _vigia(c):
        if isinstance(c, QgsVectorLayer) and _arquivo_de(c):
            c.beforeCommitChanges.connect(lambda *_, c=c: _antes(c))

    def _antes(c):
        """Antes da primeira gravação da sessão em cada banco, guarda uma cópia dele."""
        a = _arquivo_de(c)
        if a and a not in gravados:
            gravados.append(a)
        if a and a not in copiados and a.lower().endswith((".gpkg", ".sqlite")):
            copiados.add(a)
            d = os.path.join(pasta, "copias")
            os.makedirs(d, exist_ok=True)
            n = os.path.splitext(os.path.basename(a))[0]
            _copia_sqlite(a, os.path.join(d, f'{n}_{time.strftime("%Y%m%d-%H%M%S")}.gpkg'))
            for velho in sorted(glob.glob(os.path.join(d, glob.escape(n) + "_*.gpkg")))[:-3]:
                os.remove(velho)

    if ped.get("projeto") or (not ped.get("camadas") and os.path.exists(meu)):
        P.read(ped.get("projeto") or meu)
    for a in ped.get("camadas", []):
        P.addMapLayers(_abre_arquivo(a))
    for c in P.mapLayers().values():
        _vigia(c)

    def fixas():
        return sorted(i for i, c in P.mapLayers().items() if c.providerType() != "memory")

    def por_salvar():
        return [c.name() for c in P.mapLayers().values() if isinstance(c, QgsVectorLayer) and c.providerType() != "memory" and c.isEditable() and c.isModified()]

    def guarda():
        """O projeto da sessão, para reabrir igual. O do operador nunca é alterado."""
        P.write(meu)
        return fixas()
    tinha, fim = guarda(), []

    def fecha(descartar=False):
        l = por_salvar()
        if l and not descartar:
            raise RuntimeError("Há edição não salva em " + ", ".join(l) + ". Grave com salvar=True ou feche com --descartar.")
        for c in P.mapLayers().values():
            if isinstance(c, QgsVectorLayer) and c.isEditable():
                c.rollBack()
        fim.append(1)
        print("Sessão encerrada.")

    espaco = {"__name__": "__sessao__", "__fechar__": fecha, "__inspecao__": lambda banco=None, dsg=False: _inspecao(pasta, [banco] if banco else gravados, dsg)}
    sys.path.insert(0, AQUI)
    s = dict(pid=os.getpid(), pronta=True, qgis=Qgis.QGIS_VERSION, dsgtools=dsg, camadas=[c.name() for c in P.mapLayers().values()],
             invalidas=[c.name() for c in P.mapLayers().values() if not c.isValid()])

    def mede():
        """Deixa a memória à vista de quem for abrir outra sessão."""
        s["uso_mb"], s["pico_mb"] = memoria_minha()
        _grava(os.path.join(pasta, "sessao.json"), s)
        _grava(meu_registro, dict(pid=s["pid"], pasta=pasta, uso_mb=s["uso_mb"], pico_mb=s["pico_mb"]))
    os.makedirs(REGISTRO, exist_ok=True)
    meu_registro = os.path.join(REGISTRO, f"{os.getpid()}.json")
    mede()
    ultimo = time.time()
    while not fim:
        l = [a for a in sorted(glob.glob(os.path.join(pasta, "pedido_*.py"))) if not os.path.exists(a[:-3] + ".fim")]
        if not l:
            app.processEvents()
            if time.time() - ultimo > OCIOSA and not por_salvar():
                break
            time.sleep(0.03)
            continue
        ok, t = True, time.time()
        with open(l[0], encoding="utf-8-sig") as f:
            cod = f.read()
        with open(l[0][:-3] + ".txt", "w", encoding="utf-8") as saida, contextlib.redirect_stdout(saida):
            try:
                a = ast.parse(cod, l[0])
                valor = ast.Expression(a.body.pop().value) if a.body and isinstance(a.body[-1], ast.Expr) else None
                exec(compile(a, l[0], "exec"), espaco)
                if valor is not None:                      # a última expressão é mostrada, sem precisar de print
                    v = eval(compile(valor, l[0], "eval"), espaco)
                    if v is not None:
                        print(v)
            except BaseException as x:                     # SystemExit do código não derruba a sessão
                ok = False
                print("ERRO:", "".join(traceback.format_exception(type(x), x, x.__traceback__.tb_next, limit=-4)).strip())
        if fixas() != tinha:
            tinha = guarda()
        mede()
        _grava(l[0][:-3] + ".fim", dict(ok=ok, segundos=round(time.time() - t, 2), por_salvar=[] if fim else por_salvar()))
        for velho in sorted(glob.glob(os.path.join(pasta, "pedido_*")))[:-90]:
            os.remove(velho)
        ultimo = time.time()
    P.clear()
    try:
        os.remove(meu_registro)
    except OSError:
        pass
    sys.stdout.flush()
    os._exit(0)                                            # o fim do QGIS sem janela às vezes trava; aqui já não há nada aberto


def _simples(c):
    """Traço fino e liso, uma cor por tipo, para comparar com a imagem. Área só com contorno."""
    from qgis.core import QgsCategorizedSymbolRenderer, QgsFillSymbol, QgsLineSymbol, QgsMarkerSymbol, QgsRendererCategory, QgsSingleSymbolRenderer
    g = c.geometryType()
    g = getattr(g, "value", g)

    def s(cor, larg="0.5"):
        if g == 1:
            return QgsLineSymbol.createSimple(dict(line_color=cor, line_width=larg, capstyle="round", joinstyle="round"))
        if g == 2:
            return QgsFillSymbol.createSimple(dict(style="no", outline_color=cor, outline_width=larg))
        return QgsMarkerSymbol.createSimple(dict(name="circle", color=cor, size="2.4", outline_color="#000000", outline_width="0.2"))
    if c.name().startswith("aux_revisao"):
        return c.setRenderer(QgsSingleSymbolRenderer(s("#ff00ff", "0.7")))
    if c.name().startswith("aux_"):
        return c.setRenderer(QgsSingleSymbolRenderer(s("#ffffff", "0.3")))
    k = c.fields().indexOf("tipo")
    v = sorted((x for x in c.uniqueValues(k) if x is not None and str(x) != "NULL"), key=str) if k >= 0 else []
    if not 1 < len(v) <= 24:
        return c.setRenderer(QgsSingleSymbolRenderer(s(CORES[sum(map(ord, c.name())) % len(CORES)])))
    m = c.editorWidgetSetup(k).config().get("map") or {}
    nomes = {str(b): a for q in (m if isinstance(m, list) else [m]) for a, b in q.items()}
    l = [QgsRendererCategory(x, s(CORES[i % len(CORES)]), nomes.get(str(x)) or f"tipo {x}") for i, x in enumerate(v)]
    c.setRenderer(QgsCategorizedSymbolRenderer("tipo", l + [QgsRendererCategory(None, s("#ffffff"), "sem tipo")]))


def _inspecao(pasta, bancos, dsg=False):
    """Copia os bancos e monta inspecao.qgz, só para leitura, com traço simples ou, com dsg=True, a simbologia da EDGV. Chamar de novo atualiza a cópia, sem duplicar."""
    from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer, QgsWkbTypes
    from qgis.PyQt.QtXml import QDomDocument
    P = QgsProject.instance()
    if not bancos:
        bancos = sorted({a for c in P.mapLayers().values() if isinstance(c, QgsVectorLayer) and (a := _arquivo_de(c)) and a.lower().endswith(".gpkg") and os.path.getsize(a) < 3e8})
    if not bancos:
        raise RuntimeError("Nenhum banco GeoPackage nesta sessão. Diga qual com --banco.")
    d = os.path.join(pasta, "inspecao")
    os.makedirs(d, exist_ok=True)
    Q, tot, ordem = QgsProject(), {}, []
    fundo = [c for c in P.mapLayers().values() if isinstance(c, QgsRasterLayer) and c.isValid()]
    estilo = {c.name(): c for c in P.mapLayers().values() if isinstance(c, QgsVectorLayer)}
    for b in bancos:
        cp = os.path.join(d, os.path.basename(b))
        _copia_sqlite(b, cp)
        for c in _abre_arquivo(cp):
            if not isinstance(c, QgsVectorLayer) or not c.isSpatial() or not c.featureCount():
                continue
            q = os.path.join(AQUI, "estilos", c.name() + ".qml")
            if not dsg:
                _simples(c)
            elif os.path.exists(q):
                doc = QDomDocument()                       # loadNamedStyle usaria antes o estilo guardado no banco
                with open(q, encoding="utf-8") as f:
                    doc.setContent(f.read())
                c.importNamedStyle(doc)
                if hasattr(c.renderer(), "rootRule"):      # a faixa de proximidade serve para editar e cobre a imagem
                    for x in c.renderer().rootRule().descendants():
                        if x.label().strip().lower() in ("buffer", "vértices"):
                            x.setActive(False)
            elif c.name() in estilo:
                m = estilo[c.name()]
                c.setRenderer(m.renderer().clone())
            c.setReadOnly(True)
            tot[c.name()] = c.featureCount()
            ordem.append((not c.name().startswith("aux_"), int(QgsWkbTypes.geometryType(c.wkbType()).value if hasattr(QgsWkbTypes.geometryType(c.wkbType()), "value") else QgsWkbTypes.geometryType(c.wkbType())), c.name(), c))
    for *_, c in sorted(ordem, key=lambda x: x[:3]):       # flags, pontos, linhas, áreas; a imagem embaixo
        Q.addMapLayer(c, False)
        Q.layerTreeRoot().addLayer(c)
    for c in fundo:
        r = c.clone()
        Q.addMapLayer(r, False)
        Q.layerTreeRoot().addLayer(r)
    # sem sistema de coordenadas no projeto, a imagem aparece longe das vias
    Q.setCrs(next((c.crs() for c in fundo + [x[-1] for x in ordem] if c.crs().isValid()), P.crs()))
    arq = os.path.join(d, "inspecao.qgz")
    if not Q.write(arq):
        raise RuntimeError(f"Não consegui escrever {arq}: {Q.error()}")
    Q.clear()
    print(f"Cópia para inspeção: {arq}\n" + ", ".join(f"{n}: {q}" for n, q in tot.items()) + ("" if fundo else "\nSem imagem ao fundo: use --camada <imagem>.") + "\nSe ela já está aberta no QGIS, tecle F5.")


def _blocos(args):
    """blocos.py precisa do Python do QGIS; se este não for ele, chama o certo."""
    if not os.path.exists(os.path.join(AQUI, "blocos.py")):
        print("Este agente não divide a área em blocos.")
        return 1
    try:
        import qgis.core  # noqa: F401
    except ImportError:
        py = achar_python()
        if not py:
            print("Não achei o Python do QGIS. Defina QGIS_PYTHON com o caminho do python-qgis.bat (pasta bin do QGIS).")
            return 1
        return subprocess.run([py, os.path.join(AQUI, "blocos.py")] + args, env=dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")).returncode
    sys.path.insert(0, AQUI)
    import blocos
    r = blocos.main(args)
    sys.stdout.flush()
    os._exit(r or 0)                                       # o fim do QGIS sem janela às vezes trava


def main():
    for f in (sys.stdout, sys.stderr):
        if hasattr(f, "reconfigure"):
            f.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:2] == ["blocos"]:
        return _blocos(sys.argv[2:])
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("acao", choices=["testar", "abrir", "rodar", "esperar", "ver", "fechar", "servir"])
    a.add_argument("codigo", nargs="?")
    a.add_argument("--pasta", default="sessao_qgis")
    a.add_argument("--projeto")
    a.add_argument("--camada", action="append", default=[])
    a.add_argument("--espera", type=float, default=100)
    a.add_argument("--banco")
    for x in ("so-atualizar", "estilo-dsg", "descartar", "forcar"):
        a.add_argument("--" + x, action="store_true")
    o = a.parse_args()
    pasta = os.path.abspath(o.pasta)
    if o.acao == "testar":
        return testar()
    if o.acao == "servir":
        return servir(pasta)
    if o.acao == "abrir":
        return abrir(pasta, o.projeto, o.camada, forcar=o.forcar)
    if o.acao == "rodar":
        if o.codigo in (None, "-"):
            sys.stdin.reconfigure(encoding="utf-8")
            cod = sys.stdin.read()
        else:
            with open(o.codigo, encoding="utf-8-sig") as f:
                cod = f.read()
        return _pede(pasta, cod, o.espera)
    if o.acao == "esperar":
        l = sorted(glob.glob(os.path.join(pasta, "pedido_*.py")))
        return _mostra(pasta, int(re.findall(r"\d+", os.path.basename(l[-1]))[0]), o.espera) if l else 0
    if o.acao == "ver":
        return ver(pasta, o.banco, o.so_atualizar, o.espera, o.camada, o.estilo_dsg)
    return fechar(pasta, o.descartar, o.forcar)


if __name__ == "__main__":
    sys.exit(main())
