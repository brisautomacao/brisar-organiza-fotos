"""
Camada de sinais por modelo local (ONNX), sem LLM e sem rede.

Porta do classifica_midia.py e do detectar.py que rodam na máquina drone:
  - nitidez: variância do Laplaciano (qualidade técnica da foto)
  - rosto: YuNet (face_yunet.onnx), com a mesma decodificação e NMS do drone
  - placa: YOLO11 (placa_yolo11.onnx), risco de privacidade
  - situação: capa | retrato | cena_pessoa | b-roll | cena | descartar (mesmas regras do drone)

Modelos: não são versionados. Ficam em scores/modelos/ ou no caminho de BRISAR_MODELOS_DIR.
Para copiar do drone:
  scp otavio@drone:'~/fotos/modelos/*.onnx' scores/modelos/

Saída: scores.csv (uma linha por foto, sem as duplicadas). Pontuar é retomável: fotos que já têm
linha em scores.csv não são analisadas de novo.

Quem decide a pasta continua sendo humano, llm ou treino. Estes sinais são entrada para eles.
"""
import os
from pathlib import Path

import numpy as np
from PIL import Image

MODELOS = Path(os.environ.get("BRISAR_MODELOS_DIR", Path(__file__).resolve().parent / "modelos"))
MODELO_ROSTO = "face_yunet.onnx"
MODELO_PLACA = "placa_yolo11.onnx"

LIMIAR_ROSTO = 0.6        # confiança mínima de rosto (drone: detectar.rostos)
LIMIAR_PLACA = 0.35       # confiança mínima de placa (drone: detectar.placas)
ROSTO_GRANDE = 0.07       # rosto com mais de 7% da área da foto (drone: classifica_midia)
NITIDEZ_BORRADA = 40      # abaixo disso a foto é descartada (drone: _situacao)
NITIDEZ_BOA = 200         # b-roll vertical precisa passar disso (drone: _situacao)
_PLACA_LADO = 640

CAMPOS_SCORES = ["id", "arquivo", "w", "h", "orientacao", "nitidez", "n_rostos", "tem_rosto",
                 "maior_rosto", "rosto_grande", "n_placas", "tem_placa", "situacao", "riscos"]


def nitidez(img):
    """variância do Laplaciano em tons de cinza. Foto lisa = 0; foto com detalhe = alto."""
    a = np.asarray(img.convert("L"), dtype="float32")
    lap = (a[1:-1, 1:-1] * 4 - a[:-2, 1:-1] - a[2:, 1:-1] - a[1:-1, :-2] - a[1:-1, 2:])
    return round(float(lap.var()), 1)


def situacao(nitidez_, orientacao, tem_rosto, rosto_grande):
    """regra do drone (classifica_midia._situacao), aplicada a uma foto"""
    if tem_rosto and rosto_grande:
        return "retrato"          # pessoa em close: capa / talking head
    if tem_rosto:
        return "cena_pessoa"      # pessoa ao longe
    if nitidez_ < NITIDEZ_BORRADA:
        return "descartar"        # borrada
    if orientacao == "vertical" and nitidez_ > NITIDEZ_BOA:
        return "b-roll"           # cena boa vertical
    return "cena"                 # paisagem / ambiente


def _orientacao(w, h):
    if not (w and h):
        return ""
    r = w / h
    return "vertical" if r < 0.9 else "horizontal" if r > 1.1 else "quadrado"


def _nms(caixas, iou_limite):
    if not caixas:
        return []
    cx = np.array([[c[0], c[1], c[0] + c[2], c[1] + c[3], c[4]] for c in caixas], dtype=np.float32)
    ordem = cx[:, 4].argsort()[::-1]
    guardar = []
    while ordem.size:
        i = ordem[0]
        guardar.append(caixas[int(i)])
        if ordem.size == 1:
            break
        xx1 = np.maximum(cx[i, 0], cx[ordem[1:], 0])
        yy1 = np.maximum(cx[i, 1], cx[ordem[1:], 1])
        xx2 = np.minimum(cx[i, 2], cx[ordem[1:], 2])
        yy2 = np.minimum(cx[i, 3], cx[ordem[1:], 3])
        inter = np.maximum(0, xx2 - xx1) * np.maximum(0, yy2 - yy1)
        area_i = (cx[i, 2] - cx[i, 0]) * (cx[i, 3] - cx[i, 1])
        area_o = (cx[ordem[1:], 2] - cx[ordem[1:], 0]) * (cx[ordem[1:], 3] - cx[ordem[1:], 1])
        iou = inter / (area_i + area_o - inter + 1e-9)
        ordem = ordem[1:][iou <= iou_limite]
    return guardar


class Detector:
    """sessões ONNX carregadas uma vez por processo (como no drone)"""
    _cache = {}

    def __init__(self, rostos=True, placas=True):
        self.s_rosto = self._sessao(MODELO_ROSTO) if rostos else None
        self.s_placa = self._sessao(MODELO_PLACA) if placas else None

    @classmethod
    def _sessao(cls, nome):
        if nome not in cls._cache:
            caminho = MODELOS / nome
            if not caminho.exists():
                raise FileNotFoundError(
                    f"modelo ausente: {caminho}. Copie do drone: "
                    f"scp otavio@drone:'~/fotos/modelos/*.onnx' {MODELOS}/")
            import onnxruntime as ort
            opcoes = ort.SessionOptions()
            opcoes.intra_op_num_threads = 4
            opcoes.log_severity_level = 3
            cls._cache[nome] = ort.InferenceSession(str(caminho), opcoes,
                                                   providers=["CPUExecutionProvider"])
        return cls._cache[nome]

    def rostos(self, img, limiar=LIMIAR_ROSTO):
        """img PIL -> [(x, y, w, h, score)] normalizados (0 a 1). YuNet: 3 escalas, sem âncora."""
        entrada = img.convert("RGB").resize((640, 640), Image.BILINEAR)
        cru = np.asarray(entrada, dtype=np.float32)[:, :, ::-1]   # RGB -> BGR
        x = np.ascontiguousarray(cru.transpose(2, 0, 1)[None])
        nomes = [o.name for o in self.s_rosto.get_outputs()]
        saidas = dict(zip(nomes, self.s_rosto.run(nomes, {"input": x})))
        caixas = []
        for estrato in (8, 16, 32):
            cls = saidas[f"cls_{estrato}"][0]
            obj = saidas[f"obj_{estrato}"][0]
            bb = saidas[f"bbox_{estrato}"][0]
            lado = 640 // estrato
            for i in range(lado):
                for j in range(lado):
                    k = i * lado + j
                    conf = float(np.sqrt(max(cls[k][0], 0) * max(obj[k][0], 0)))
                    if conf < limiar:
                        continue
                    bx, by, bw, bh = (float(v) for v in bb[k])
                    cx = (j + bx) * estrato
                    cy = (i + by) * estrato
                    w = float(np.exp(bw) * estrato)
                    h = float(np.exp(bh) * estrato)
                    caixas.append((cx - w / 2, cy - h / 2, w, h, conf))
        caixas = _nms(caixas, 0.3)
        caixas.sort(key=lambda c: -c[4])
        return [(max(0, cx / 640), max(0, cy / 640), w / 640, h / 640, s)
                for cx, cy, w, h, s in caixas]

    def placas(self, img, limiar=LIMIAR_PLACA):
        """img PIL -> [(x, y, w, h, score)] normalizados. YOLO11 com letterbox 640."""
        W, H = img.size
        escala = min(_PLACA_LADO / W, _PLACA_LADO / H)
        nw, nh = max(1, int(round(W * escala))), max(1, int(round(H * escala)))
        px, py = (_PLACA_LADO - nw) // 2, (_PLACA_LADO - nh) // 2
        tela = Image.new("RGB", (_PLACA_LADO, _PLACA_LADO), (114, 114, 114))
        tela.paste(img.convert("RGB").resize((nw, nh), Image.BILINEAR), (px, py))
        x = np.asarray(tela, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
        saida = self.s_placa.run(None, {"images": x})[0][0]   # (5, N)
        caixas = []
        for k in range(saida.shape[1]):
            conf = float(saida[4, k])
            if conf < limiar:
                continue
            cx, cy, w, h = (float(v) for v in saida[:4, k])
            caixas.append((cx - w / 2, cy - h / 2, w, h, conf))
        caixas = _nms(caixas, 0.45)
        caixas.sort(key=lambda c: -c[4])
        fim = []
        for x0, y0, w, h, s in caixas:
            x0 = (x0 - px) / escala
            y0 = (y0 - py) / escala
            w, h = w / escala, h / escala
            x0, y0 = max(0.0, x0), max(0.0, y0)
            fim.append((x0 / W, y0 / H, min(w / W, 1.0), min(h / H, 1.0), s))
        return fim


def analisa(img, det):
    """todos os sinais de uma foto PIL, no formato de uma linha de scores.csv"""
    w, h = img.size
    nit = nitidez(img)
    rostos = det.rostos(img) if det.s_rosto else []
    placas = det.placas(img) if det.s_placa else []
    # área do maior rosto como fração da foto (regra do drone) e lado maior (regra do detectar.py)
    maior_area = max((rw * rh for _, _, rw, rh, _ in rostos), default=0.0)
    maior_lado = max((max(rw, rh) for _, _, rw, rh, _ in rostos), default=0.0)
    tem_rosto = len(rostos) > 0
    rosto_grande = maior_area > ROSTO_GRANDE
    orient = _orientacao(w, h)
    sit = situacao(nit, orient, tem_rosto, rosto_grande)
    riscos = []
    if placas:
        riscos.append("placa")
    if sit == "descartar":
        riscos.append("borrada")
    return {"w": w, "h": h, "orientacao": orient, "nitidez": nit,
            "n_rostos": len(rostos), "tem_rosto": int(tem_rosto),
            "maior_rosto": round(maior_lado, 4), "rosto_grande": int(rosto_grande),
            "n_placas": len(placas), "tem_placa": int(bool(placas)),
            "situacao": sit, "riscos": ";".join(riscos)}


def pontuar(trabalho):
    """analisa as fotos da pasta de trabalho e grava scores.csv (retomável)"""
    from deterministico.comum import le_csv, escreve_csv

    trabalho = Path(trabalho)
    origem = Path((trabalho / "origem.txt").read_text(encoding="utf-8").strip())
    caminho_csv = trabalho / "scores.csv"
    feitos = {str(r["id"]): r for r in le_csv(caminho_csv)}
    fotos = [f for f in le_csv(trabalho / "fotos.csv")
             if f["tipo"] == "foto" and not f.get("duplicada_de")]
    pendentes = [f for f in fotos if str(f["id"]) not in feitos]
    print(f"{len(fotos)} fotos, {len(feitos)} já pontuadas, {len(pendentes)} para analisar")
    if not pendentes:
        return caminho_csv

    det = Detector()
    linhas = list(feitos.values())
    for n, f in enumerate(pendentes, 1):
        try:
            with Image.open(origem / f["arquivo"]) as img:
                img.load()
                sinais = analisa(img, det)
        except Exception as e:  # uma foto ilegível não derruba a rodada
            print(f"  ! {f['arquivo']}: {e}")
            continue
        linhas.append({"id": f["id"], "arquivo": f["arquivo"], **sinais})
        if n % 25 == 0:
            escreve_csv(caminho_csv, CAMPOS_SCORES, linhas)
            print(f"  {n}/{len(pendentes)}")
    escreve_csv(caminho_csv, CAMPOS_SCORES, linhas)
    print(f"scores.csv: {len(linhas)} fotos")
    return caminho_csv
