"""Ponto de entrada do .exe: liga o servidor e abre o navegador."""
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from app.main import app

HOST = "127.0.0.1"
PORTA = int(sys.argv[1]) if len(sys.argv) > 1 else 8000  # opcional: ConversorNFe.exe 9000


def ja_esta_rodando() -> bool:
    try:
        with urllib.request.urlopen(f"http://{HOST}:{PORTA}/openapi.json", timeout=2) as resposta:
            return app.title.encode() in resposta.read()
    except OSError:
        return False


def porta_livre() -> int:
    for porta in (PORTA, 0):  # 0 = o Windows escolhe uma porta livre
        with socket.socket() as teste:
            try:
                teste.bind((HOST, porta))
                return teste.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("Nenhuma porta livre.")


def main():
    if ja_esta_rodando():
        print("O conversor já está ligado. Abrindo o navegador...")
        webbrowser.open(f"http://{HOST}:{PORTA}")
        time.sleep(3)
        return

    porta = porta_livre()
    endereco = f"http://{HOST}:{porta}"
    servidor = uvicorn.Server(uvicorn.Config(app, host=HOST, port=porta, log_level="warning"))

    def abrir_quando_pronto():
        while not servidor.started:
            time.sleep(0.1)
        print(f"\n  Conversor ligado em {endereco}\n  Para desligar, feche esta janela.\n", flush=True)
        webbrowser.open(endereco)

    threading.Thread(target=abrir_quando_pronto, daemon=True).start()
    servidor.run()


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        print(f"Não foi possível ligar o conversor: {erro}")
        input("Aperte Enter para fechar.")
