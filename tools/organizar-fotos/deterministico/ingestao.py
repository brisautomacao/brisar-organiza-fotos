"""
Camada determinística 1: lê a pasta de fotos e escreve fotos.csv.

Só lê. Nunca altera as originais. Sem LLM e sem internet (cidade vem da biblioteca offline).

Saída: <pasta>/organizar-fotos/fotos.csv e origem.txt
Uso:   python pipeline.py ingerir "CAMINHO/DA/PASTA" [--teste 50] [--sem-cidade]
"""
import hashlib, json, math, os, re, shutil, subprocess, sys, zipfile
from datetime import datetime, timedelta
from pathlib import Path

from deterministico.comum import FOTOS, VIDEOS, CAMPOS_FOTOS, pasta_trabalho, escreve_csv, le_csv, CAMPOS_CLASSIFICACAO

try:
    from PIL import Image, ImageOps
except ImportError:
    sys.exit("Falta a biblioteca Pillow. Rode:  python3 -m pip install pillow pillow-heif")
try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIC_OK = True
except Exception:
    HEIC_OK = False
try:
    import reverse_geocoder as rg  # opcional: nome da cidade, offline
    RG_OK = True
except Exception:
    RG_OK = False
FFPROBE = shutil.which("ffprobe")  # opcional: GPS e data dos vídeos

JANELA_SEG = 15 * 60  # fotos tiradas com até 15 min de diferença podem ser "parecidas"
PARECIDA = 5          # diferença máxima (de 64 bits) pra considerar duas fotos quase iguais
GRUPO_HORAS = 6       # mais de 6 h de intervalo começa outro grupo
GRUPO_KM = 25         # e mais de 25 km do começo do grupo também


def data_da_foto(ex, caminho):
    try:
        bruto = ex.get_ifd(0x8769).get(36867) or ex.get(306)  # DateTimeOriginal ou DateTime
        if bruto:
            return datetime.strptime(str(bruto)[:19], "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass
    return datetime.fromtimestamp(os.path.getmtime(caminho))


def gps_do_exif(ex):
    """(lat, lon) em graus decimais, ou None se a foto não tem localização"""
    try:
        gi = ex.get_ifd(0x8825)
    except Exception:
        return None
    if not gi or 2 not in gi or 4 not in gi:
        return None
    try:
        lat = sum(float(x) * f for x, f in zip(gi[2], (1, 1 / 60, 1 / 3600)))
        lon = sum(float(x) * f for x, f in zip(gi[4], (1, 1 / 60, 1 / 3600)))
    except Exception:
        return None
    if str(gi.get(1, "N")).upper().startswith("S"):
        lat = -lat
    if str(gi.get(3, "E")).upper().startswith("W"):
        lon = -lon
    if (lat == 0 and lon == 0) or abs(lat) > 90 or abs(lon) > 180:
        return None
    return (round(lat, 6), round(lon, 6))


def info_video(caminho):
    """data e GPS de um vídeo, lidos com ffprobe (se estiver instalado)"""
    quando = datetime.fromtimestamp(os.path.getmtime(caminho))
    if not FFPROBE:
        return quando, None
    try:
        out = subprocess.run([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", str(caminho)],
                             capture_output=True, text=True, timeout=60).stdout
        tags = {k.lower(): v for k, v in json.loads(out)["format"].get("tags", {}).items()}
    except Exception:
        return quando, None
    gps = None
    loc = next((v for k, v in tags.items() if "location" in k), "")
    m = re.search(r"([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)", loc)
    if m:
        gps = (round(float(m.group(1)), 6), round(float(m.group(2)), 6))
    ct = tags.get("creation_time")
    if ct:
        try:
            utc = datetime.fromisoformat(ct.replace("Z", "+00:00"))
            if gps:  # hora local aproximada: 1 hora por 15 graus de longitude
                quando = utc.replace(tzinfo=None) + timedelta(hours=round(gps[1] / 15))
            else:
                quando = utc.astimezone().replace(tzinfo=None)
        except Exception:
            pass
    return quando, gps


def km_entre(a, b):
    la1, lo1 = map(math.radians, a)
    la2, lo2 = map(math.radians, b)
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def agrupa(itens):
    """dia e lugar: muda de grupo se passar de 6 h ou andar mais de 25 km"""
    itens.sort(key=lambda x: x["data"])
    contagem, atual, ultimo, ancora = {}, None, None, None
    for it in itens:
        novo = atual is None or (it["data"] - ultimo) > timedelta(hours=GRUPO_HORAS)
        if not novo and ancora and it["gps"] and km_entre(ancora, it["gps"]) > GRUPO_KM:
            novo = True
        if novo:
            dia = it["data"].strftime("%Y-%m-%d")
            contagem[dia] = contagem.get(dia, 0) + 1
            atual = f"{dia} lugar {contagem[dia]}"
            ancora = None
        if ancora is None and it["gps"]:
            ancora = it["gps"]
        it["grupo"] = atual
        ultimo = it["data"]
    return itens


def acha_cidades(itens):
    if not RG_OK:
        return
    com = [i for i in itens if i["gps"]]
    if not com:
        return
    for it, r in zip(com, rg.search([i["gps"] for i in com], mode=1)):
        it["cidade"] = r.get("name", "")
        it["pais"] = r.get("cc", "")


def impressao_visual(img):
    """hash de diferença 8x8 (64 bits): fotos parecidas dão números parecidos"""
    p = img.convert("L").resize((9, 8), Image.BILINEAR)
    px = list(p.tobytes())
    bits = 0
    for lin in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[lin * 9 + col] > px[lin * 9 + col + 1])
    return bits


def impressao_arquivo(caminho):
    h = hashlib.sha1()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


MIDIA = FOTOS | VIDEOS


def prepara_origem(caminho):
    """
    Aceita três entradas e devolve sempre uma pasta de fotos:
      - uma pasta com fotos: usada direto
      - um .zip: extraído para "<nome>-extraido" ao lado do zip
      - uma pasta que contém .zip (ex.: partes de um Google Takeout): todos os zips vão para
        "<pasta>-extraido"
    Só fotos e vídeos são extraídos. O zip original não é alterado. Se a pasta extraída já existe,
    é reaproveitada, então rodar de novo não duplica nada.
    """
    p = Path(caminho).expanduser().resolve()
    if p.is_file() and p.suffix.lower() == ".zip":
        zips, destino = [p], p.with_name(p.stem + "-extraido")
    elif p.is_dir() and any(x.suffix.lower() == ".zip" for x in p.iterdir()):
        zips, destino = sorted(x for x in p.iterdir() if x.suffix.lower() == ".zip"), p.with_name(p.name + "-extraido")
    elif p.is_dir():
        return p
    else:
        sys.exit(f"Não achei a pasta nem o .zip: {p}")

    # 1ª passada: valida todos os nomes antes de criar qualquer coisa (zip-slip aborta sem sobra)
    entradas = []
    for z in zips:
        with zipfile.ZipFile(z) as zf:
            for m in zf.infolist():
                nome = m.filename
                if m.is_dir() or nome.startswith("__MACOSX/") or Path(nome).suffix.lower() not in MIDIA:
                    continue
                alvo = (destino / nome).resolve()
                if destino.resolve() not in alvo.parents and alvo != destino.resolve():
                    sys.exit(f"Zip com caminho suspeito, abortado: {nome}")
                entradas.append((z, m, alvo))

    destino.mkdir(exist_ok=True)
    total = 0
    abertos = {z: zipfile.ZipFile(z) for z in zips}
    try:
        for z, m, alvo in entradas:
            if alvo.exists() and alvo.stat().st_size == m.file_size:
                total += 1
                continue
            alvo.parent.mkdir(parents=True, exist_ok=True)
            with abertos[z].open(m) as src, open(alvo, "wb") as dst:
                shutil.copyfileobj(src, dst)
            total += 1
    finally:
        for zf in abertos.values():
            zf.close()
    for z in zips:
        print(f"  extraído: {z.name}")
    print(f"Fotos e vídeos disponíveis em: {destino} ({total} arquivos)")
    return destino


def ingerir(origem, teste=0, sem_cidade=False):
    """Lê a pasta (ou o .zip) e escreve fotos.csv. Devolve o caminho da pasta de trabalho."""
    origem = prepara_origem(origem)
    trabalho = pasta_trabalho(origem)
    trabalho.mkdir(parents=True, exist_ok=True)
    (trabalho / "cartelas").mkdir(exist_ok=True)

    arquivos = sorted(p for p in origem.rglob("*") if p.is_file() and not p.name.startswith("."))
    fotos = [p for p in arquivos if p.suffix.lower() in FOTOS]
    videos = [p for p in arquivos if p.suffix.lower() in VIDEOS]
    if teste:
        fotos = fotos[:teste]
    print(f"Achei {len(fotos)} fotos e {len(videos)} vídeos em {origem}")
    if not HEIC_OK and any(p.suffix.lower() in (".heic", ".heif") for p in fotos):
        print("Aviso: tem foto HEIC do iPhone e falta o pillow-heif. Rode: python3 -m pip install pillow-heif")
    if not FFPROBE and videos:
        print("Aviso: sem ffprobe, a localização dos vídeos não é lida (instale o ffmpeg).")

    linhas, vistos, lidas, problemas = [], {}, [], []
    for n, p in enumerate(fotos, 1):
        rel = str(p.relative_to(origem))
        try:
            dig = impressao_arquivo(p)
            if dig in vistos:
                linhas.append({"id": "", "arquivo": rel, "tipo": "duplicada", "duplicada_de": vistos[dig]})
                continue
            with Image.open(p) as img:
                ex = img.getexif()
                gps = gps_do_exif(ex)
                modelo = str(ex.get(272, "") or ex.get(271, "")).strip()
                quando = data_da_foto(ex, p)
                img = ImageOps.exif_transpose(img)
                largura, altura = img.size
                img = img.convert("RGB")
                vis = impressao_visual(img)
            vistos[dig] = rel
            lidas.append({"arquivo": rel, "data": quando, "vis": vis, "gps": gps,
                          "camera": modelo, "largura": largura, "altura": altura, "tipo": "foto"})
        except Exception:
            problemas.append(rel)
            linhas.append({"id": "", "arquivo": rel, "tipo": "nao_abriu"})
        if n % 200 == 0:
            print(f"  lidas {n} de {len(fotos)}...")

    # números fixos: quem já tinha número numa rodada anterior continua com ele
    antigos = {l["arquivo"]: int(l["id"]) for l in le_csv(trabalho / "fotos.csv") if l.get("id")}
    lidas.sort(key=lambda x: x["data"])
    proximo = max(antigos.values(), default=0) + 1
    for f in lidas:
        if f["arquivo"] in antigos:
            f["id"] = antigos[f["arquivo"]]
        else:
            f["id"] = proximo
            proximo += 1

    # quase iguais: compara com as vizinhas no tempo
    for i, f in enumerate(lidas):
        for g in reversed(lidas[max(0, i - 80): i]):
            if (f["data"] - g["data"]).total_seconds() > JANELA_SEG:
                break
            if bin(f["vis"] ^ g["vis"]).count("1") <= PARECIDA:
                f["parecida_com"] = g.get("parecida_com") or g["id"]
                break

    vids = []
    for p in videos:
        quando, gps = info_video(p)
        vids.append({"arquivo": str(p.relative_to(origem)), "data": quando, "gps": gps, "camera": "",
                     "largura": "", "altura": "", "tipo": "video"})

    agrupa(lidas + vids)
    if not sem_cidade:
        acha_cidades(lidas + vids)

    def linha(f, tipo):
        g = f.get("gps")
        return {"id": f.get("id", ""), "arquivo": f["arquivo"], "data": f["data"].strftime("%Y-%m-%d %H:%M:%S"),
                "tipo": tipo, "duplicada_de": "", "parecida_com": f.get("parecida_com", ""),
                "cartela": "", "camera": f.get("camera", ""),
                "largura": f.get("largura", ""), "altura": f.get("altura", ""),
                "lat": g[0] if g else "", "lon": g[1] if g else "",
                "grupo": f.get("grupo", ""), "cidade": f.get("cidade", ""), "pais": f.get("pais", ""),
                "visual": f"{f['vis']:016x}" if "vis" in f else ""}

    saida = [linha(f, "foto") for f in lidas] + [linha(v, "video") for v in vids] + linhas
    escreve_csv(trabalho / "fotos.csv", CAMPOS_FOTOS, saida)
    (trabalho / "origem.txt").write_text(str(origem), encoding="utf-8")
    if not (trabalho / "classificacao.csv").exists():
        escreve_csv(trabalho / "classificacao.csv", CAMPOS_CLASSIFICACAO, [])

    dup = sum(1 for l in linhas if l["tipo"] == "duplicada")
    par = sum(1 for f in lidas if f.get("parecida_com"))
    com_gps = sum(1 for f in lidas if f["gps"])
    grupos = len({f["grupo"] for f in lidas + vids if f.get("grupo")})
    print()
    print("Pronto. Nada foi alterado na sua pasta.")
    print(f"  {len(lidas)} fotos lidas, {dup} duplicadas exatas, {par} quase iguais a outra")
    print(f"  {com_gps} fotos com localização (GPS) de {len(lidas)}")
    print(f"  {grupos} grupos de dia e lugar, {len(videos)} vídeos")
    if problemas:
        print(f"  {len(problemas)} arquivos não abriram (fotos.csv, tipo nao_abriu)")
    print(f"Pasta de trabalho: {trabalho}")
    return trabalho
