"""
Ponto de entrada. Cada etapa diz no nome de qual camada ela é.

  ingerir    deterministico   lê a pasta e gera fotos.csv
  cartelas   deterministico   desenha as cartelas que alguém vai rotular
  treinar    treino           propaga rótulos por vizinhança e monta a amostra de validação
  avaliar    treino           confere a amostra preenchida e decide se as sugestões são liberadas
  aplicar    deterministico   copia as fotos para "Fotos organizadas" (nunca mexe nas originais)
  visao      deterministico   exporta visao.json, o retrato que a página de visão lê
  catalogo   deterministico   exporta catalogo.json, o mapa da coleção que a IA da pessoa lê
  pontuar    sinais           nitidez, rosto e placa por modelo local (ONNX); grava scores.csv

Só a camada llm/ usa modelo de linguagem, e ela não tem etapa nesta lista: escreve
classificacao.csv por fora, com origem=llm.

Uso:
  python pipeline.py ingerir "CAMINHO/DA/PASTA" [--teste N] [--sem-cidade]
  python pipeline.py cartelas "CAMINHO/DA/PASTA"
  python pipeline.py treinar "CAMINHO/DA/PASTA"
  python pipeline.py avaliar "CAMINHO/DA/PASTA"
  python pipeline.py aplicar "CAMINHO/DA/PASTA" [--simular] [--por-ano] [--por-mes] [--por-lugar]
  python pipeline.py visao "CAMINHO/DA/PASTA"
  python pipeline.py catalogo "CAMINHO/DA/PASTA"
  python pipeline.py pontuar "CAMINHO/DA/PASTA"
  python pipeline.py quiz "CAMINHO/DA/PASTA"          (página para rotular pelas miniaturas)
  python pipeline.py painel "CAMINHO/DA/PASTA"        (página de órbitas ao vivo)
"""
import argparse
import os
import shutil
from pathlib import Path

from deterministico import ingestao, cartelas, aplicar, visao, catalogo
from deterministico.comum import pasta_trabalho
from treino import propaga, avalia, calibra


VISUAL = Path(__file__).resolve().parent / "visual" / "orbitas.html"
QUIZ = Path(__file__).resolve().parent / "visual" / "quiz.html"


def fotos_json(trabalho):
    """Lista de fotos para a página de rotular: id, data, pasta atual e origem."""
    from deterministico.comum import le_csv
    trabalho = Path(trabalho)
    fotos = le_csv(trabalho / "fotos.csv")
    rotulos = {str(l["id"]): l for l in le_csv(trabalho / "classificacao.csv")}
    lista = []
    for f in fotos:
        if f.get("tipo") != "foto" or f.get("duplicada_de"):
            continue
        r = rotulos.get(str(f["id"]), {})
        lista.append({"id": int(f["id"]), "data": (f.get("data") or "")[:10],
                      "pasta": r.get("pasta", "") or "", "origem": r.get("origem", "") or ""})
    pastas = sorted({x["pasta"] for x in lista if x["pasta"]})
    return {"fotos": lista, "pastas": pastas}


def salva_rotulos(trabalho, lista):
    """Grava os rótulos que a pessoa escolheu na página (origem humano) e atualiza a visão.
    Um rótulo humano novo troca o anterior, porque é a escolha de quem olha as fotos."""
    limpos = []
    for r in lista:
        pasta = str(r.get("pasta", "")).strip()
        if not pasta:
            continue
        limpos.append({"id": int(r["id"]), "pasta": pasta})
    gravados, _ = rotula(trabalho, limpos, origem="humano")
    atualiza_visao(trabalho)
    return {"gravados": gravados}


def gera_miniaturas(origem, trabalho):
    """Miniaturas de 240 px em trabalho/miniaturas/<id>.jpg, para a página de rotular."""
    from PIL import Image, ImageOps
    from deterministico.comum import le_csv
    origem, trabalho = Path(origem), Path(trabalho)
    destino = trabalho / "miniaturas"
    destino.mkdir(parents=True, exist_ok=True)
    feitas = falhas = 0
    for f in le_csv(trabalho / "fotos.csv"):
        if f.get("tipo") != "foto" or f.get("duplicada_de"):
            continue
        saida = destino / f"{f['id']}.jpg"
        if saida.exists():
            feitas += 1
            continue
        arq = origem / f["arquivo"]
        if not arq.exists():
            achados = list(origem.rglob(Path(f["arquivo"]).name))
            arq = achados[0] if achados else None
        try:
            im = ImageOps.exif_transpose(Image.open(arq)).convert("RGB")
            im.thumbnail((240, 240))
            im.save(saida, "JPEG", quality=75)
            feitas += 1
        except Exception:
            falhas += 1
    print(f"Miniaturas: {feitas} prontas, {falhas} sem imagem legível")
    return feitas


def _servidor(trabalho, porta, pagina, nome_pagina):
    """Sobe o servidor local da pasta de trabalho. GET /api/fotos e POST /api/rotular
    são as duas portas que a página de rotular usa. Ouve só em 127.0.0.1."""
    import functools
    import http.server
    import json
    import threading
    import webbrowser

    trava = threading.Lock()

    class Local(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, codigo, corpo):
            dados = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(dados)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(dados)

        def do_GET(self):
            if self.path.split("?")[0] == "/api/fotos":
                with trava:
                    return self._json(200, fotos_json(trabalho))
            return super().do_GET()

        def do_POST(self):
            if self.path.split("?")[0] != "/api/rotular":
                return self._json(404, {"erro": "rota não existe"})
            try:
                tamanho = int(self.headers.get("Content-Length", "0"))
                lista = json.loads(self.rfile.read(tamanho).decode("utf-8") or "[]")
                if not isinstance(lista, list):
                    raise ValueError("esperava uma lista")
                with trava:
                    resposta = salva_rotulos(trabalho, lista)
            except Exception as exc:
                return self._json(400, {"erro": str(exc)})
            return self._json(200, resposta)

    trabalho = Path(trabalho)
    trabalho.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(pagina, trabalho / nome_pagina)
    handler = functools.partial(Local, directory=str(trabalho))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", porta), handler)
    url = f"http://127.0.0.1:{srv.server_address[1]}/{nome_pagina}"
    print(f"{url}  (Ctrl+C para parar)")
    if not os.environ.get("BRISAR_FOTOS_SEM_NAVEGADOR"):
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


def painel(trabalho, porta):
    """Serve a pasta de trabalho em 127.0.0.1 e abre a página de órbitas, que se atualiza sozinha.

    Fica no ar até Ctrl+C. O agente roda em segundo plano; a pessoa só vê as fotos
    entrando nos planetas. Nada sai da máquina: o servidor só escuta no próprio computador.
    """
    print("Painel:", end=" ")
    _servidor(trabalho, porta, VISUAL, "painel.html")


def quiz(origem, trabalho, porta):
    """Página para rotular as fotos olhando as miniaturas. Cada pasta digitada vira rótulo humano."""
    gera_miniaturas(origem, trabalho)
    print("Quiz de rótulos:", end=" ")
    _servidor(trabalho, porta, QUIZ, "quiz.html")


def atualiza_visao(trabalho):
    """Regenera visao.json. Chamada depois de cada etapa que muda o que a página mostra
    (rotular, treinar, avaliar), para o painel ao vivo acompanhar a classificação."""
    caminho, dados = visao.exporta(trabalho)
    c_caminho, c_dados = catalogo.exporta(trabalho)
    print(f"Visão atualizada: {dados['total']} fotos em {len(dados['pastas'])} pastas ({caminho}); "
          f"catálogo com {c_dados['total']} itens ({c_caminho})")
    return dados


def rotula(trabalho, rotulos, origem="llm"):
    """Grava rótulos feitos pelo agente (origem llm). Nunca escreve origem humana
    e nunca sobrescreve um rótulo humano que já existe."""
    from deterministico.comum import le_csv, escreve_csv, le_classificacao, CAMPOS_CLASSIFICACAO
    trabalho = Path(trabalho)
    atuais = le_csv(trabalho / "classificacao.csv")
    # humano: a escolha de quem olha as fotos troca rótulo anterior; llm nunca troca humano
    humanos = set() if origem == "humano" else {str(l["id"]) for l in atuais if l.get("origem") == "humano"}
    novas, puladas = [], []
    for r in rotulos:
        if str(r["id"]) in humanos:
            puladas.append(str(r["id"]))
            continue
        novas.append({"id": r["id"], "pasta": str(r["pasta"]).strip(), "tags": r.get("tags", ""),
                      "origem": origem, "confianca": r.get("confianca", "1")})
    trocados = {str(n["id"]) for n in novas}
    mantidos = [l for l in atuais if str(l["id"]) not in trocados]
    escreve_csv(trabalho / "classificacao.csv", CAMPOS_CLASSIFICACAO, mantidos + novas)
    return len(novas), puladas


def main():
    ap = argparse.ArgumentParser(description="Organiza fotos por camadas: determinística, treino, LLM opcional.")
    sub = ap.add_subparsers(dest="etapa", required=True)

    p = sub.add_parser("ingerir", help="(determinística) lê a pasta e gera fotos.csv")
    p.add_argument("pasta")
    p.add_argument("--teste", type=int, default=0)
    p.add_argument("--sem-cidade", action="store_true")

    p = sub.add_parser("cartelas", help="(determinística) desenha as cartelas sem rótulo")
    p.add_argument("pasta")

    p = sub.add_parser("treinar", help="(treino) propaga rótulos e monta a amostra de validação")
    p.add_argument("pasta")

    p = sub.add_parser("avaliar", help="(treino) confere a amostra e libera ou não as sugestões")
    p.add_argument("pasta")

    p = sub.add_parser("calibrar", help="(treino) varre os limiares por leave-one-out sobre os rótulos")
    p.add_argument("pasta")
    p.add_argument("--meta", type=float, default=0.95)

    p = sub.add_parser("aplicar", help="(determinística) copia para Fotos organizadas")
    p.add_argument("pasta")
    p.add_argument("--simular", action="store_true")
    p.add_argument("--por-ano", action="store_true")
    p.add_argument("--por-mes", action="store_true")
    p.add_argument("--por-lugar", action="store_true")
    p = sub.add_parser("visao", help="(determinística) exporta visao.json para a página de visão")
    p.add_argument("pasta")
    p = sub.add_parser("catalogo", help="(determinística) exporta catalogo.json, o mapa que a IA da pessoa lê")
    p.add_argument("pasta")
    p = sub.add_parser("rotular", help="(rótulos do agente) lê um JSON [{id, pasta, tags?}] e grava como origem llm")
    p.add_argument("pasta")
    p.add_argument("arquivo_json")
    p = sub.add_parser("quiz", help="(rótulos) página interativa para rotular as fotos pelas miniaturas")
    p.add_argument("pasta")
    p.add_argument("--porta", type=int, default=8766)
    p = sub.add_parser("painel", help="(visão) serve a página de órbitas em 127.0.0.1 e abre no navegador")
    p.add_argument("pasta")
    p.add_argument("--porta", type=int, default=8765)
    p = sub.add_parser("pontuar", help="(sinais) nitidez, rosto e placa por modelo local; grava scores.csv")
    p.add_argument("pasta")

    a = ap.parse_args()
    if a.etapa == "ingerir":
        ingestao.ingerir(a.pasta, teste=a.teste, sem_cidade=a.sem_cidade)
        return
    origem = Path(a.pasta).expanduser().resolve()
    trabalho = pasta_trabalho(origem)
    if a.etapa == "cartelas":
        cartelas.monta(origem)
    elif a.etapa == "treinar":
        propaga.propaga(trabalho)
        atualiza_visao(trabalho)
    elif a.etapa == "avaliar":
        avalia.avalia(trabalho)
        atualiza_visao(trabalho)
    elif a.etapa == "calibrar":
        calibra.calibra(trabalho, meta=a.meta)
    elif a.etapa == "aplicar":
        aplicar.aplica(trabalho, simular=a.simular, por_ano=a.por_ano, por_mes=a.por_mes, por_lugar=a.por_lugar)
    elif a.etapa == "pontuar":
        from scores import sinais  # numpy e onnxruntime só nesta etapa
        sinais.pontuar(trabalho)
    elif a.etapa == "visao":
        caminho, _ = visao.exporta(trabalho)
        print(f"Visão gerada: {caminho}")
    elif a.etapa == "catalogo":
        caminho, dados = catalogo.exporta(trabalho, origem)
        print(f"Catálogo gerado: {dados['total']} itens em {len(dados['pastas'])} pastas ({caminho})")
    elif a.etapa == "painel":
        painel(trabalho, a.porta)
    elif a.etapa == "quiz":
        quiz(origem, trabalho, a.porta)
    elif a.etapa == "rotular":
        import json
        gravados, puladas = rotula(trabalho, json.loads(Path(a.arquivo_json).read_text(encoding="utf-8")))
        print(f"{gravados} rótulos gravados como llm.")
        if puladas:
            print(f"{len(puladas)} ignorados (já têm rótulo humano).")
        atualiza_visao(trabalho)


if __name__ == "__main__":
    main()
