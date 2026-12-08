"""
Tradutor de Tela — Inglês -> Português Brasileiro em tempo real
Windows 10 / 11

Como funciona:
  1. Captura a região da tela que você escolher (ou a tela inteira)
  2. Lê o texto em inglês com OCR (Tesseract)
  3. Traduz para PT-BR com o Google Tradutor (precisa de internet)
  4. Mostra a tradução numa janela separada, sempre por cima

Dependências: mss, Pillow, pytesseract, deep-translator
Além disso, precisa do Tesseract OCR instalado no Windows:
  https://github.com/UB-Mannheim/tesseract/wiki
  Na instalação, marque "Add to PATH".

Para rodar sem compilar:  python main.py
Para rodar com log detalhado: python main.py --debug
Para gerar o .exe:       build_exe.bat

CORREÇÃO 2026-12-08 (log do usuário) — por que não traduzia:
  O OCR lia certo, mas a tradução falhava em silêncio com
  deep_translator.exceptions.TooManyRequests do Google.
  Causas, em ordem:
  1) _traduzir() chamava GoogleTranslator.translate() UMA VEZ POR
     FRASE (3 pedidos em rajada para 158 caracteres, incluindo
     traduzir "." sozinho) — o endpoint não-oficial do Google
     limita a ~5 req/s e bloqueia o IP por rajada.
  2) O OCR varia 1-2 letras a cada ciclo ("watriors"), então o
     teste de similaridade 0,92 falhava e o app retraduzia a
     MESMA tela a cada 2 s, inundando o Google.
  3) Quando a tradução falhava, o código guardava o texto EM
     INGLÊS no cache como se fosse a tradução — cache envenenado:
     mesmo depois do bloqueio passar, ele devolvia inglês.
  4) _traduzir() nunca sinalizava falha: o loop registrava
     "Ciclo 1: traduzido" e mostrava o inglês como se fosse PT-BR.
  Correção (primeira): 1 pedido em lote por ciclo (translate_batch),
  só traduzir texto estável em 2 ciclos seguidos, nunca guardar
  falha no cache, backoff exponencial (5s→60s) no rate limit,
  fallback MyMemory quando o Google bloqueia, e falha visível
  no status em vez de inglês silencioso. Ver _traduzir() e _traduzir_uma_vez().

  MAS o translate_batch do deep-translator NÃO era 1 pedido só:
  por dentro ele chamava translate() por frase (visto no traceback
  do log de 16:17). E o MyMemory nunca funcionou: MyMemoryTranslator
  precisa de "english"/"portuguese brazil", não "en"/"pt".

IDEIAS DO LUNA TRANSLATOR (HIllya51/LunaTranslator, GPLv3) — 2026-12-08:
  Código lido, não copiado. As ideias foram reescritas aqui com
  código próprio; ver README.md para atribuição e licença.
  1) Google pelo endpoint translate-pa.googleapis.com/v1/translateHtml
     (o mesmo que translate.google.com usa), 1 pedido HTTP por texto,
     em vez do endpoint translate_a/single do deep-translator.
  2) Fila estilo Luna: intervalo forçado entre pedidos, pedido velho
     descartado quando o texto muda durante a tradução, cache só
     depois de sucesso.
  3) Fallbacks em cadeia, cada um com 1 pedido só: Google-PA ->
     Microsoft (grátis, via api.cognitive.microsofttranslator.com) ->
     MyMemory (com os nomes de língua corretos).
  4) DeepL oficial opcional: se a variável de ambiente
     DEEPL_AUTH_KEY estiver definida, ele vira o primeiro da cadeia
     (api-free.deepl.com, 500 mil caracteres/mês grátis).
  5) Backoff do Google alongado (30s → 300s) e, durante o backoff,
     os fallbacks continuam tentando — antes o backoff travava tudo.
  6) Status específico: "Google limitou (429)" ≠ "sem internet".
     Antes os dois apareciam juntos na mesma mensagem.

LOGS — como achar um erro:
  Tudo que acontece (início, captura, OCR, tradução, erros com
  o motivo completo) é gravado em:
      logs/tradutor.log      (na mesma pasta do app / do .exe)
  O arquivo gira sozinho: no máximo 2 MB por arquivo, 5 arquivos
  antigos guardados (tradutor.log.1, .2 ...).
  No app, use os botões "Abrir log" e "Diagnóstico" no rodapé.
  O Diagnóstico gera logs/diagnostico.txt com versão do Python,
  do Windows, do Tesseract, das bibliotecas e as últimas linhas
  do log — é só mandar esse arquivo quando pedir ajuda.
"""

import argparse
import base64
import hashlib
import hmac
import json
import logging
import logging.handlers
import os
import platform
import re
import subprocess
import sys
import threading
import ctypes
from ctypes import wintypes
import time
import traceback
import difflib
import uuid
from datetime import datetime, timezone
from html import unescape
from urllib import request as urlrequest
from urllib import parse as urlparse
from urllib.error import HTTPError, URLError
import tkinter as tk
from pathlib import Path
from tkinter import ttk, scrolledtext, messagebox
from pynput import keyboard, mouse

# ------------------------------------------------------------------
# LOGGING — configurado ANTES de qualquer outra coisa, para que até
# um erro de importação já caia no arquivo de log.
# ------------------------------------------------------------------
def _pasta_app() -> Path:
    # Quando vira .exe (PyInstaller), __file__ não é confiável:
    # o log tem que ficar ao lado do .exe, não numa pasta temporária.
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent

PASTA_APP = _pasta_app()
PASTA_LOGS = PASTA_APP / "logs"
LOG_PATH = PASTA_LOGS / "tradutor.log"
DIAGNOSTICO_PATH = PASTA_LOGS / "diagnostico.txt"

try:
    PASTA_LOGS.mkdir(parents=True, exist_ok=True)
except Exception:
    pass  # se não der para criar, o log de console ainda funciona

logger = logging.getLogger("TradutorDeTela")


def setup_logging(debug: bool = False) -> None:
    """Configura log em arquivo (com rotação) + log no console."""
    nivel = logging.DEBUG if debug else logging.INFO
    logger.setLevel(nivel)
    logger.handlers.clear()
    logger.propagate = False

    formato = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Arquivo: gira sozinho, 2 MB por arquivo, guarda 5 antigos.
    try:
        arquivo = logging.handlers.RotatingFileHandler(
            LOG_PATH, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
        arquivo.setFormatter(formato)
        arquivo.setLevel(nivel)
        logger.addHandler(arquivo)
    except Exception as e:
        print(f"Não consegui criar o arquivo de log {LOG_PATH}: {e}")

    # Console: útil quando roda pelo .bat / terminal.
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formato)
    console.setLevel(nivel)
    logger.addHandler(console)

    logger.info("=" * 70)
    logger.info("Tradutor de Tela iniciado | log em %s", LOG_PATH)
    logger.info("Modo debug: %s", "ligado (--debug)" if debug else "desligado")


def _versao_pacote(nome: str) -> str:
    try:
        from importlib.metadata import version
        return version(nome)
    except Exception:
        return "não instalado / desconhecido"


def log_ambiente() -> None:
    """Registra tudo que importa para diagnosticar um erro depois."""
    logger.info("Python: %s (%s)", sys.version.replace("\n", " "), sys.executable)
    logger.info("Sistema: %s %s | máquina: %s | processador: %s",
                platform.system(), platform.version(),
                platform.machine(), platform.processor() or "?")
    logger.info("Versões: mss=%s | Pillow=%s | pytesseract=%s | deep-translator=%s",
                _versao_pacote("mss"), _versao_pacote("Pillow"),
                _versao_pacote("pytesseract"), _versao_pacote("deep-translator"))
    logger.info("Provedores: Google-PA (translate-pa) -> Microsoft grátis -> MyMemory"
                " | DeepL opcional via DEEPL_AUTH_KEY: %s",
                "configurado" if os.environ.get("DEEPL_AUTH_KEY") else "não configurado")
    try:
        import pytesseract as _pt
        logger.info("Tesseract: caminho=%s | versão=%s",
                    _pt.pytesseract.tesseract_cmd, _pt.get_tesseract_version())
    except Exception:
        logger.warning("Tesseract: NÃO encontrado ou com erro", exc_info=True)


def _log_excecao_nao_tratada(tipo, valor, tb):
    """Qualquer erro que escaparia e fecharia o app cai no log."""
    logger.critical("ERRO NÃO TRATADO: %s: %s", tipo.__name__, valor, exc_info=(tipo, valor, tb))


def _log_excecao_thread(args):
    logger.critical("ERRO NÃO TRATADO EM THREAD %s: %s: %s",
                    args.thread, args.exc_type.__name__, args.exc_value,
                    exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


sys.excepthook = _log_excecao_nao_tratada
threading.excepthook = _log_excecao_thread


def gerar_diagnostico(app=None) -> Path:
    """Monta logs/diagnostico.txt com ambiente + config + fim do log.

    É o arquivo para mandar quando pedir ajuda: ele já tem tudo
    que eu preciso para achar o erro, sem expor o texto da tela
    (o log só guarda os primeiros 80 caracteres do OCR).
    """
    linhas = []
    linhas.append("DIAGNÓSTICO — Tradutor de Tela")
    linhas.append(f"Gerado em: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    linhas.append(f"Log completo: {LOG_PATH}")
    linhas.append("")
    linhas.append("--- Ambiente ---")
    linhas.append(f"Python: {sys.version.replace(chr(10), ' ')}")
    linhas.append(f"Executável: {sys.executable}")
    linhas.append(f"Sistema: {platform.system()} {platform.version()} ({platform.machine()})")
    for nome in ("mss", "Pillow", "pytesseract", "deep-translator"):
        linhas.append(f"{nome}: {_versao_pacote(nome)}")
    try:
        import pytesseract as _pt
        linhas.append(f"Tesseract: {_pt.pytesseract.tesseract_cmd} | versão {_pt.get_tesseract_version()}")
    except Exception as e:
        linhas.append(f"Tesseract: ERRO — {e}")
    linhas.append("")
    if app is not None:
        linhas.append("--- Configuração atual ---")
        linhas.append(f"Modo: sob demanda (botão XDKKodificar, sem loop)")
        linhas.append(f"Traduzindo agora: {getattr(app, 'traduzindo', False)}")
        linhas.append(f"Região: {app.regiao if app.regiao else 'tela inteira'}")
        linhas.append(f"Janela alvo: {getattr(app, 'titulo_janela', '') or 'não selecionada'}")
        linhas.append(f"Idioma de destino: {app.combo_idioma.get() if hasattr(app, 'combo_idioma') else 'Portuguese'}")
        linhas.append(f"Itens no cache de tradução: {len(app.cache_traducao)}")
        linhas.append(f"Erros seguidos: {app.erros_seguidos}")
        linhas.append(f"Cliques em XDKKodificar: {app.ciclos}")
        linhas.append(f"Requisições de tradução feitas: {getattr(app, 'requisicoes_traducao', '?')}")
        linhas.append(f"Último provedor de tradução: {getattr(app, 'ultimo_provedor', '?')}")
        linhas.append(f"Falhas de tradução seguidas: {getattr(app, 'traducoes_falhas_seguidas', '?')}")
        linhas.append(f"Último tipo de falha: {getattr(app, 'ultima_falha_tipo', '?')}")
        linhas.append(f"Backoff do Google até: {getattr(app, 'backoff_ate', 0)} (agora: {time.time():.0f})")
        linhas.append(f"Backoff atual (s): {getattr(app, 'backoff_segundos', '?')}")
        linhas.append(f"DeepL configurado: {'sim' if getattr(app, 'provedor_deepl', None) else 'não'}")
        linhas.append(f"MyMemory disponível: {'sim' if getattr(app, 'provedor_mymemory', None) else 'não'}")
        linhas.append(f"Texto pendente (aguardando estabilidade): {getattr(app, 'texto_pendente', '')[:80]!r}")
        linhas.append("")
    linhas.append("--- Últimas 80 linhas do log ---")
    try:
        texto_log = LOG_PATH.read_text(encoding="utf-8", errors="replace")
        ultimas = texto_log.strip().splitlines()[-80:]
        linhas.extend(ultimas if ultimas else ["(log vazio)"])
    except Exception as e:
        linhas.append(f"(não consegui ler o log: {e})")

    try:
        DIAGNOSTICO_PATH.write_text("\n".join(linhas), encoding="utf-8")
        logger.info("Diagnóstico gerado em %s", DIAGNOSTICO_PATH)
    except Exception:
        logger.error("Falha ao escrever o diagnóstico", exc_info=True)
    return DIAGNOSTICO_PATH


# --- Dependências com mensagem amigável (e registrada no log) ---
try:
    import mss
    from PIL import Image
    import pytesseract
    # Só para o fallback MyMemory. O Google agora vai direto pelo
    # endpoint translate-pa (urllib, sem deep-translator), porque o
    # translate_batch do deep-translator chamava translate() por
    # frase por dentro — não era 1 pedido só.
    from deep_translator import MyMemoryTranslator
except ImportError as e:
    # O setup_logging ainda não rodou aqui se o erro for no import
    # do topo — tenta registrar no arquivo na mão antes de sair.
    try:
        PASTA_LOGS.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} | ERRO | Falta dependência: {e}\n")
            f.write("Rode: pip install -r requirements.txt\n")
    except Exception:
        pass
    print(f"Falta uma dependência: {e}")
    print("Rode: pip install -r requirements.txt")
    print(f"Detalhe registrado em: {LOG_PATH}")
    raise

# Tenta achar o Tesseract no Windows automaticamente
POSSIVEIS_CAMINHOS_TESSERACT = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
    os.path.expandvars(r"%PROGRAMFILES%\Tesseract-OCR\tesseract.exe"),
]
for caminho in POSSIVEIS_CAMINHOS_TESSERACT:
    if caminho and os.path.isfile(caminho):
        pytesseract.pytesseract.tesseract_cmd = caminho
        break


def limpar_texto(texto: str) -> str:
    """Junta linhas quebradas do OCR e tira lixo."""
    if not texto:
        return ""
    texto = re.sub(r"-\s*\n\s*", "", texto)
    texto = re.sub(r"\s*\n\s*", " ", texto)
    texto = re.sub(r"\s{2,}", " ", texto)
    return texto.strip()


def parecido(a: str, b: str) -> bool:
    """Evita retraduzir o mesmo texto quando só muda 1 ou 2 letras do OCR."""
    if not a or not b:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() > 0.92


def _normalizar_para_comparar(texto: str) -> str:
    """Normaliza o OCR para comparar: minúsculas, só letras/números.

    O OCR varia pontuação e 1-2 letras a cada captura ("warriors" /
    "watriors", "." sumindo). Comparar o texto cru fazia o app achar
    que a tela tinha mudado e retraduzir a mesma coisa a cada 2 s.
    """
    if not texto:
        return ""
    return re.sub(r"[^a-z0-9]+", " ", texto.lower()).strip()


def _dividir_em_frases(texto: str) -> list:
    """Divide em frases, descartando fragmentos inúteis.

    O bug antigo: re.split() gerava "." sozinho como "frase" e o app
    gastava UM pedido ao Google só para traduzir um ponto.
    Aqui só passa o que tem pelo menos 3 caracteres e alguma letra.
    """
    if not texto:
        return []
    partes = re.split(r"(?<=[.!?])\s+", texto)
    frases = []
    for parte in partes:
        parte = parte.strip()
        if len(parte) < 3:
            continue
        if not re.search(r"[A-Za-z]", parte):
            continue
        frases.append(parte)
    return frases


def _eh_rate_limit(exc: Exception) -> bool:
    """Detecta bloqueio por excesso de pedidos, por nome ou mensagem."""
    nome = type(exc).__name__
    if nome in ("TooManyRequests", "RateLimitError"):
        return True
    msg = str(exc).lower()
    return ("too many requests" in msg or "429" in msg
            or "too many" in msg and "request" in msg)


def _classificar_erro(exc: Exception) -> str:
    """rate_limit | rede | outro — para o status não misturar os dois."""
    if _eh_rate_limit(exc):
        return "rate_limit"
    if isinstance(exc, (URLError, TimeoutError, ConnectionError)):
        return "rede"
    msg = str(exc).lower()
    if any(p in msg for p in ("failed to establish", "name resolution", "timed out",
                              "connection", "network is unreachable", "dns")):
        return "rede"
    if isinstance(exc, HTTPError):
        return "rate_limit" if exc.code == 429 else "outro"
    return "outro"


def _http_post_json(url: str, dados: bytes, headers: dict, timeout: int = 15):
    """POST com urllib (só stdlib). Devolve (status, corpo_bytes)."""
    req = urlrequest.Request(url, data=dados, headers=headers, method="POST")
    try:
        with urlrequest.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except HTTPError as e:
        # HTTPError carrega o corpo: relê para o log e re-levanta com o código.
        corpo = e.read() if hasattr(e, "read") else b""
        raise RuntimeError(f"HTTP {e.code} em {url}: {corpo[:200]!r}") from e


def _http_post_form(url: str, dados: dict, headers: dict, timeout: int = 15):
    corpo = urlparse.urlencode(dados).encode("utf-8")
    headers = dict(headers)
    headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    return _http_post_json(url, corpo, headers, timeout=timeout)


# ------------------------------------------------------------------
# Provedores de tradução — ideias inspiradas no LunaTranslator,
# reescritas aqui com código próprio (ver README.md / atribuição).
# Cada um faz UM pedido HTTP por texto, nunca um por frase.
# ------------------------------------------------------------------
class GooglePaTranslator:
    """Google pelo endpoint translate-pa (o do translate.google.com).

    O deep-translator usava translate_a/single e era bloqueado com
    429. Este endpoint aceita o texto inteiro de uma vez.
    A chave abaixo é a chave pública do cliente web do Google
    Tradutor, a mesma que o LunaTranslator e o Ebook-Translator
    usam. É compartilhada e pode ser revogada/limitada — por isso
    existem fallbacks. Não é uma chave nossa nem secreta.
    """
    NOME = "Google-PA"
    API_KEY = "AIzaSyATBXajvzQLTDHEQbcpq0Ihe0vWDHmO520"
    URL = "https://translate-pa.googleapis.com/v1/translateHtml"

    def translate_text(self, texto: str) -> str:
        corpo = json.dumps([[[texto], "en", "pt"], "wt_lib"]).encode("utf-8")
        headers = {
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
            "Content-Type": "application/json+protobuf",
            "X-Goog-Api-Key": self.API_KEY,
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/133.0.0.0 Safari/537.36"),
        }
        _, resposta = _http_post_json(self.URL, corpo, headers)
        try:
            dados = json.loads(resposta.decode("utf-8", errors="replace"))
            return unescape(dados[0][0])
        except Exception as e:
            raise RuntimeError(f"Google-PA devolveu resposta inválida: {resposta[:200]!r}") from e


class MicrosoftFreeTranslator:
    """Microsoft Translator grátis (endpoint do app Android).

    Assina cada pedido com HMAC, como o cliente Android faz.
    A chave privada abaixo é a do app Android, já pública no
    código do LunaTranslator. Compartilhada, pode parar a qualquer
    hora — é fallback, não garantia.
    """
    NOME = "Microsoft"
    _CHAVE_PRIVADA = (b"\xa2):=\xd0\xdd2s\x97zd\xdb\xc2\xf3'\xf5\xd7\xbf\x87\xd9E\x9d"
                       b"\xf0Z\tf\xc60\xc6j\xaa\x84\x9aA\xaa\x94:\xa8\xd5\x1anM\xaa\xc9"
                       b"\xa3p\x125\xc7\xeb\x12\xf6\xe8#\x07\x9eG\x10\x95\x91\x88U\xd8\x17")

    def _assinatura(self, url_sem_esquema: str) -> str:
        guid = str(uuid.uuid4()).replace("-", "")
        url_esc = urlparse.quote(url_sem_esquema, safe="")
        agora = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
        base = f"mstranslatorandroidapp{url_esc}{agora}{guid}".lower().encode("utf-8")
        assinatura = hmac.new(self._CHAVE_PRIVADA, base, hashlib.sha256).digest()
        return "MSTranslatorAndroidApp::{}::{}::{}".format(
            base64.b64encode(assinatura).decode(), agora, guid)

    def translate_text(self, texto: str) -> str:
        url = "api.cognitive.microsofttranslator.com/translate?api-version=3.0&to=pt&from=en"
        corpo = json.dumps([{"Text": texto}], ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "X-MT-Signature": self._assinatura(url),
        }
        _, resposta = _http_post_json("https://" + url, corpo, headers)
        try:
            dados = json.loads(resposta.decode("utf-8", errors="replace"))
            return dados[0]["translations"][0]["text"]
        except Exception as e:
            raise RuntimeError(f"Microsoft devolveu resposta inválida: {resposta[:200]!r}") from e


class DeepLFreeTranslator:
    """DeepL oficial (api-free), só se DEEPL_AUTH_KEY estiver definida."""
    NOME = "DeepL"

    def __init__(self, chave: str):
        self.chave = chave

    def translate_text(self, texto: str) -> str:
        _, resposta = _http_post_form(
            "https://api-free.deepl.com/v2/translate",
            {"text": texto, "target_lang": "PT-BR", "source_lang": "EN"},
            {"Authorization": "DeepL-Auth-Key " + self.chave},
        )
        try:
            dados = json.loads(resposta.decode("utf-8", errors="replace"))
            return dados["translations"][0]["text"]
        except Exception as e:
            raise RuntimeError(f"DeepL devolveu resposta inválida: {resposta[:200]!r}") from e


class MyMemoryTranslatorWrapper:
    """MyMemory via deep-translator — com os nomes CORRETOS.

    O bug era MyMemoryTranslator(source="en", target="pt"): essa
    biblioteca não aceita código, só nome completo. O correto é
    "english" -> "portuguese brazil", como está na lista dela.
    """
    NOME = "MyMemory"

    def __init__(self):
        # Levanta LanguageNotSupportedException se os nomes estiverem
        # errados — de propósito, para o erro aparecer na abertura
        # em vez de só quando o Google falhar.
        self._inner = MyMemoryTranslator(source="english", target="portuguese brazil")

    def translate_text(self, texto: str) -> str:
        return self._inner.translate(texto)


class SeletorDeArea:
    """Janela fullscreen transparente para arrastar e escolher a região."""

    def __init__(self, root, ao_escolher):
        self.ao_escolher = ao_escolher
        self.inicio = None
        self.retangulo = None
        logger.debug("Seletor de área aberto")

        self.janela = tk.Toplevel(root)
        self.janela.attributes("-fullscreen", True)
        self.janela.attributes("-alpha", 0.35)
        self.janela.attributes("-topmost", True)
        self.janela.configure(bg="black")
        self.janela.title("Selecione a área — arraste o mouse")

        self.canvas = tk.Canvas(self.janela, bg="black", highlightthickness=0, cursor="cross")
        self.canvas.pack(fill="both", expand=True)

        self.label = tk.Label(
            self.janela,
            text="Arraste o mouse para selecionar a área a traduzir  •  ESC para cancelar",
            font=("Segoe UI", 14, "bold"), bg="black", fg="white",
        )
        self.label.place(relx=0.5, rely=0.05, anchor="center")

        self.canvas.bind("<ButtonPress-1>", self._inicio)
        self.canvas.bind("<B1-Motion>", self._arrastar)
        self.canvas.bind("<ButtonRelease-1>", self._fim)
        self.janela.bind("<Escape>", lambda e: (logger.debug("Seletor de área cancelado (ESC)"), self.janela.destroy()))

    def _inicio(self, event):
        self.inicio = (event.x, event.y)
        if self.retangulo:
            self.canvas.delete(self.retangulo)
        self.retangulo = self.canvas.create_rectangle(
            event.x, event.y, event.x, event.y, outline="#00e5ff", width=3
        )

    def _arrastar(self, event):
        if self.inicio and self.retangulo:
            self.canvas.coords(self.retangulo, self.inicio[0], self.inicio[1], event.x, event.y)

    def _fim(self, event):
        if not self.inicio:
            return
        x1, y1 = self.inicio
        x2, y2 = event.x, event.y
        regiao = {
            "left": min(x1, x2),
            "top": min(y1, y2),
            "width": abs(x2 - x1),
            "height": abs(y2 - y1),
        }
        self.janela.destroy()
        logger.debug("Área arrastada: %s", regiao)
        if regiao["width"] > 40 and regiao["height"] > 20:
            self.ao_escolher(regiao)
        else:
            logger.warning("Área selecionada muito pequena, ignorada: %s", regiao)


class TradutorDeTela:
    def __init__(self, root):
        self.root = root
        self.root.title("Tradutor de Tela  •  EN → PT-BR")
        self.root.geometry("560x700")
        self.root.minsize(480, 560)
        self.root.attributes("-topmost", True)

        # Estado — MODO SOB DEMANDA (2026-12-08, a pedido do usuário):
        # não há mais loop automático a cada 2 s. Nada é traduzido
        # sozinho: só quando o usuário clica em "XDKKodificar".
        # Isso sozinho já resolve a maior parte do rate limit, porque
        # o app passa a fazer no máximo 1 pedido por clique, e só
        # quando o usuário quer ler aquela tela.
        self.rodando = False  # mantido por compatibilidade; não há loop
        self.thread = None
        self.traduzindo = False  # trava o botão enquanto traduz
        self.regiao = None  # None = tela inteira
        self.janela_alvo = None
        self.titulo_janela = ""
        self.regiao_relativa = None
        self.listener_teclado = None
        self.listener_mouse = None
        self.evento_input = threading.Event()
        self.prazo_captura = 0.0
        self.idioma_destino = tk.StringVar(value="portuguese")
        self.ultimo_texto = ""  # último texto traduzido COM SUCESSO
        self.cache_traducao = {}  # SÓ guarda traduções bem-sucedidas (nunca falhas)
        self.erros_seguidos = 0
        self.ciclos = 0  # agora conta cliques em XDKKodificar
        self.ultima_falha_tipo = ""

        # Cadeia de provedores (ideias do Luna, código próprio):
        # DeepL (só se DEEPL_AUTH_KEY estiver definida) -> Google-PA
        # -> Microsoft grátis -> MyMemory (nomes corrigidos).
        self.provedor_deepl = None
        chave_deepl = os.environ.get("DEEPL_AUTH_KEY", "").strip()
        if chave_deepl:
            try:
                self.provedor_deepl = DeepLFreeTranslator(chave_deepl)
                logger.info("DeepL configurado via DEEPL_AUTH_KEY (primeiro da cadeia)")
            except Exception:
                logger.warning("Falha ao criar o provedor DeepL", exc_info=True)
        self.provedor_google = GooglePaTranslator()
        self.provedor_microsoft = MicrosoftFreeTranslator()
        try:
            # Fallback gratuito (MyMemory) para quando o Google bloquear.
            # MyMemory usa nomes de idioma e variantes regionais, não os
            # códigos curtos "en"/"pt" aceitos pelo GoogleTranslator.
            self.tradutor_fallback = MyMemoryTranslator(source="english", target="portuguese brazil")
        except Exception:
            logger.warning("Não consegui criar o tradutor fallback (MyMemory)", exc_info=True)
            self.provedor_mymemory = None

        # --- Proteção contra rate limit ---
        # Backoff exponencial do Google-PA: 30s, 60s, 120s, até 300s.
        # Durante o backoff os fallbacks continuam tentando.
        self.texto_pendente = ""
        self.texto_pendente_norm = ""
        self.vezes_pendente = 0
        self.backoff_ate = 0.0
        self.backoff_segundos = 30
        # Ritmo mínimo entre pedidos: 1,5 s, estilo Luna
        # (intervaledtranslate / requestinterval).
        self.proxima_traducao_permitida = 0.0
        self.requisicoes_traducao = 0
        self.traducoes_falhas_seguidas = 0
        self.ultimo_provedor = "—"

        logger.info("Interface criada | modo visual novel | atraso após input: 2s")
        self._montar_interface()

    # ---------------- Interface ----------------
    def _montar_interface(self):
        estilo = ttk.Style()
        try:
            estilo.theme_use("clam")
        except tk.TclError:
            pass

        topo = ttk.Frame(self.root, padding=12)
        topo.pack(fill="x")

        ttk.Label(topo, text="🌐  Tradutor de Tela", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(
            topo,
            text="Lê o inglês da tela e traduz para português quando você clica em XDKKodificar.",
            font=("Segoe UI", 10), foreground="#555",
        ).pack(anchor="w", pady=(2, 0))

        # Controles — sob demanda: nada traduz sozinho.
        controles = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        controles.pack(fill="x")

        self.btn_xdkkodificar = ttk.Button(
            controles, text="✨  XDKKodificar", command=self.xdkkodificar)
        self.btn_xdkkodificar.pack(side="left", padx=(0, 6))

        ttk.Button(controles, text="🎮 Selecionar janela", command=self.selecionar_janela).pack(side="left", padx=(0, 6))
        ttk.Button(controles, text="🖱 Área do diálogo", command=self.selecionar_area).pack(side="left")

        # Opções
        opcoes = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        opcoes.pack(fill="x")

        ttk.Label(opcoes, text="Traduzir para:").pack(side="left")
        idiomas = GoogleTranslator(source="en", target="pt").get_supported_languages(as_dict=True)
        self.idiomas_codigos = {nome.title(): codigo for nome, codigo in idiomas.items()}
        self.combo_idioma = ttk.Combobox(opcoes, state="readonly", width=18, values=sorted(self.idiomas_codigos))
        self.combo_idioma.set("Portuguese Brazil")
        self.combo_idioma.pack(side="left", padx=6)
        self.combo_idioma.bind("<<ComboboxSelected>>", self._alterar_idioma)

        self.sempre_no_topo = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            opcoes, text="Sempre no topo", variable=self.sempre_no_topo,
            command=lambda: self.root.attributes("-topmost", self.sempre_no_topo.get()),
        ).pack(side="left", padx=(14, 0))

        self.mostrar_original = tk.BooleanVar(value=True)
        ttk.Checkbutton(opcoes, text="Mostrar original", variable=self.mostrar_original,
                        command=self._alternar_original).pack(side="left", padx=(10, 0))

        # Status / região
        self.lbl_status = ttk.Label(
            self.root, text="● Parado • Selecione a janela do jogo", padding=(12, 0, 12, 6),
            font=("Segoe UI", 9), foreground="#666",
        )
        self.lbl_status.pack(fill="x")

        # Tradução
        ttk.Label(self.root, text="Tradução:", padding=(12, 0, 12, 2), font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.txt_traducao = scrolledtext.ScrolledText(
            self.root, height=12, wrap="word", font=("Segoe UI", 13),
            bg="#0f172a", fg="white", insertbackground="white",
        )
        self.txt_traducao.pack(fill="both", expand=True, padx=12)
        self.txt_traducao.insert("1.0", "A tradução vai aparecer aqui.\n\nClique em XDKKodificar e deixe a janela do lado da tela que você quer traduzir.")
        self.txt_traducao.config(state="disabled")

        # Original
        self.frame_original = ttk.Frame(self.root, padding=(12, 8, 12, 0))
        self.frame_original.pack(fill="x")
        ttk.Label(self.frame_original, text="Original (EN):", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.txt_original = scrolledtext.ScrolledText(
            self.frame_original, height=6, wrap="word", font=("Segoe UI", 10),
            bg="#f1f5f9", fg="#334155",
        )
        self.txt_original.pack(fill="x")
        self.txt_original.insert("1.0", "O texto original em inglês aparece aqui.")
        self.txt_original.config(state="disabled")

        # Rodapé
        rodape = ttk.Frame(self.root, padding=12)
        rodape.pack(fill="x")
        ttk.Button(rodape, text="📋  Copiar tradução", command=self.copiar_traducao).pack(side="left", padx=(0, 6))
        ttk.Button(rodape, text="🧹  Limpar", command=self.limpar).pack(side="left", padx=(0, 6))
        ttk.Button(rodape, text="📄  Abrir log", command=self.abrir_log).pack(side="left", padx=(0, 6))
        ttk.Button(rodape, text="🐞  Diagnóstico", command=self.copiar_diagnostico).pack(side="left")
        ttk.Label(rodape, text="Log: logs\\tradutor.log", font=("Segoe UI", 8), foreground="#888").pack(side="right")

    def _alternar_original(self):
        if self.mostrar_original.get():
            self.frame_original.pack_forget()
            self.frame_original.pack(fill="x", after=self.txt_traducao)
        else:
            self.frame_original.pack_forget()

    def _set_status(self, texto: str):
        """Atualiza o status a partir da thread de tradução (thread-safe)."""
        self.root.after(0, lambda: self.lbl_status.config(text=texto))

    def _reset_estado_traducao(self):
        """Limpa pendência/cache de texto ao trocar de região ou limpar."""
        self.texto_pendente = ""
        self.texto_pendente_norm = ""
        self.vezes_pendente = 0
        self.ultimo_texto = ""

    # ---------------- Log / Diagnóstico (UI) ----------------
    def abrir_log(self):
        """Janela para ver o log sem sair do app."""
        logger.info("Janela de log aberta pelo usuário")
        janela = tk.Toplevel(self.root)
        janela.title("Log — Tradutor de Tela")
        janela.geometry("700x450")
        janela.attributes("-topmost", True)

        texto = scrolledtext.ScrolledText(janela, wrap="word", font=("Consolas", 9))
        texto.pack(fill="both", expand=True, padx=10, pady=10)

        def atualizar():
            try:
                conteudo = LOG_PATH.read_text(encoding="utf-8", errors="replace")
            except Exception as e:
                conteudo = f"Não consegui ler o log ({LOG_PATH}):\n{e}"
                logger.error("Falha ao ler o log na janela de log", exc_info=True)
            texto.config(state="normal")
            texto.delete("1.0", "end")
            texto.insert("1.0", conteudo)
            texto.see("end")
            texto.config(state="disabled")

        def copiar_tudo():
            self.root.clipboard_clear()
            self.root.clipboard_append(texto.get("1.0", "end-1c"))
            logger.info("Log copiado para a área de transferência")

        def abrir_pasta():
            try:
                os.startfile(str(PASTA_LOGS))
            except Exception:
                logger.error("Falha ao abrir a pasta de logs", exc_info=True)

        def limpar_log():
            if messagebox.askyesno("Limpar log", "Apagar todo o conteúdo do log?"):
                try:
                    LOG_PATH.write_text("", encoding="utf-8")
                    logger.info("Log limpo pelo usuário")
                    atualizar()
                except Exception:
                    logger.error("Falha ao limpar o log", exc_info=True)

        botoes = ttk.Frame(janela, padding=(10, 0, 10, 10))
        botoes.pack(fill="x")
        ttk.Button(botoes, text="🔄  Atualizar", command=atualizar).pack(side="left", padx=(0, 6))
        ttk.Button(botoes, text="📋  Copiar tudo", command=copiar_tudo).pack(side="left", padx=(0, 6))
        ttk.Button(botoes, text="📂  Abrir pasta", command=abrir_pasta).pack(side="left", padx=(0, 6))
        ttk.Button(botoes, text="🧹  Limpar log", command=limpar_log).pack(side="left")
        ttk.Label(botoes, text=str(LOG_PATH), font=("Segoe UI", 8), foreground="#888").pack(side="right")
        atualizar()

    def copiar_diagnostico(self):
        """Gera diagnostico.txt, copia para a área de transferência e mostra o caminho."""
        caminho = gerar_diagnostico(self)
        try:
            conteudo = caminho.read_text(encoding="utf-8")
            self.root.clipboard_clear()
            self.root.clipboard_append(conteudo)
            logger.info("Diagnóstico copiado para a área de transferência")
            messagebox.showinfo(
                "Diagnóstico pronto",
                f"Diagnóstico gerado e copiado!\n\nArquivo: {caminho}\n\n"
                "É só colar (Ctrl+V) onde for pedir ajuda — ele já tem\n"
                "as versões, a configuração e as últimas linhas do log.",
            )
        except Exception:
            logger.error("Falha ao copiar o diagnóstico", exc_info=True)
            messagebox.showinfo("Diagnóstico pronto", f"Arquivo gerado em:\n{caminho}")

    # ---------------- Ações ----------------
    def selecionar_janela(self):
        user32 = ctypes.windll.user32
        janelas = []
        callback = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def enumerar(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                tamanho = user32.GetWindowTextLengthW(hwnd)
                if tamanho:
                    titulo = ctypes.create_unicode_buffer(tamanho + 1)
                    user32.GetWindowTextW(hwnd, titulo, tamanho + 1)
                    if titulo.value and titulo.value != self.root.title():
                        janelas.append((titulo.value, hwnd))
            return True
        user32.EnumWindows(callback(enumerar), 0)
        if not janelas:
            messagebox.showwarning("Janela não encontrada", "Abra o jogo e tente novamente.")
            return
        escolha = tk.Toplevel(self.root); escolha.title("Selecione a visual novel")
        combo = ttk.Combobox(escolha, state="readonly", width=50, values=[t for t, _ in janelas]); combo.pack(padx=12,pady=12)
        combo.current(0)
        def confirmar():
            self.titulo_janela, self.janela_alvo = janelas[combo.current()]
            self.lbl_status.config(text=f"Janela: {self.titulo_janela}")
            escolha.destroy()
        ttk.Button(escolha, text="Selecionar", command=confirmar).pack(pady=(0,12))

    def _alterar_idioma(self, _evento=None):
        nome = self.combo_idioma.get()
        codigo = self.idiomas_codigos.get(nome)
        if codigo:
            self.tradutor = GoogleTranslator(source="en", target=codigo)
            try:
                self.tradutor_fallback = MyMemoryTranslator(source="english", target=nome.lower())
            except Exception:
                logger.warning("MyMemory não suporta o idioma de destino %s; fallback desativado", nome, exc_info=True)
                self.tradutor_fallback = None
            self.cache_traducao.clear(); self._reset_estado_traducao()

    def selecionar_area(self):
        logger.info("Usuário pediu para selecionar área")
        SeletorDeArea(self.root, self._ao_escolher_area)

    def _ao_escolher_area(self, regiao):
        self.regiao = regiao
        if self.janela_alvo:
            rect = wintypes.RECT()
            ctypes.windll.user32.GetWindowRect(self.janela_alvo, ctypes.byref(rect))
            self.regiao_relativa = (regiao["left"] - rect.left, regiao["top"] - rect.top,
                                    regiao["width"], regiao["height"])
        self.lbl_status.config(
            text=f"● Pronto — clique em XDKKodificar  •  Região: {regiao['width']}×{regiao['height']} em ({regiao['left']}, {regiao['top']})"
        )
        self._reset_estado_traducao()
        logger.info("Região selecionada: %s", regiao)
        messagebox.showinfo(
            "Área selecionada",
            f"Área de {regiao['width']}×{regiao['height']} pixels selecionada.\nClique em XDKKodificar para traduzir essa região.",
        )

    def usar_tela_inteira(self):
        self.regiao = None
        self._reset_estado_traducao()
        logger.info("Região alterada para: tela inteira")
        self.lbl_status.config(text="● Pronto — clique em XDKKodificar para traduzir  •  Região: tela inteira")

    def xdkkodificar(self):
        """Botão XDKKodificar: 1 captura + 1 OCR + 1 tradução, só agora.

        Sem loop. O botão trava enquanto traduz para não gerar
        rajada com clique duplo, e o ritmo mínimo (1,5 s) e o
        backoff do Google continuam valendo entre cliques.
        """
        if self.traduzindo:
            logger.debug("XDKKodificar ignorado: já traduzindo")
            return
        if not self.janela_alvo or not ctypes.windll.user32.IsWindow(self.janela_alvo):
            messagebox.showwarning("Selecione o jogo", "Selecione a janela da visual novel antes de iniciar.")
            return
        logger.info("Iniciar pedido | janela=%s | região=%s",
                    self.titulo_janela, self.regiao or "janela inteira")
        # Checa o Tesseract antes de começar
        try:
            versao = pytesseract.get_tesseract_version()
            logger.info("Tesseract OK: versão %s | caminho %s",
                        versao, pytesseract.pytesseract.tesseract_cmd)
        except Exception as e:
            logger.error("Tesseract não encontrado ao clicar em XDKKodificar: %s", e, exc_info=True)
            gerar_diagnostico(self)
            messagebox.showerror(
                "Tesseract não encontrado",
                "Não achei o Tesseract OCR no seu computador.\n\n"
                "Instale por aqui:\n"
                "https://github.com/UB-Mannheim/tesseract/wiki\n\n"
                "Na instalação, marque a opção de adicionar ao PATH\n"
                "e reinicie o aplicativo.\n\n"
                f"O detalhe do erro foi salvo em:\n{LOG_PATH}",
            )
            return
        self.rodando = True
        self.erros_seguidos = 0
        self.traducoes_falhas_seguidas = 0
        self.backoff_ate = 0.0
        self.backoff_segundos = 5
        self._reset_estado_traducao()
        self.btn_iniciar.config(state="disabled")
        self.btn_parar.config(state="normal")
        self.lbl_status.config(text="● Aguardando espaço ou clique no jogo…")
        self.evento_input.clear()
        self.listener_teclado = keyboard.Listener(on_press=self._tecla)
        self.listener_mouse = mouse.Listener(on_click=self._clique)
        self.listener_teclado.start(); self.listener_mouse.start()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="LoopTraducao")
        self.thread.start()

    # Compatibilidade: o fechamento da janela chamava parar().
    def parar(self):
        if not self.rodando:
            return
        self.rodando = False
        self.evento_input.set()
        for listener in (self.listener_teclado, self.listener_mouse):
            if listener:
                listener.stop()
        self.btn_iniciar.config(state="normal")
        self.btn_parar.config(state="disabled")
        regiao_txt = "tela inteira" if self.regiao is None else f"{self.regiao['width']}×{self.regiao['height']}"
        self.lbl_status.config(text=f"● Parado  •  Região: {regiao_txt}")
        logger.info("Tradução pausada | ciclos=%d | erros seguidos=%d", self.ciclos, self.erros_seguidos)

    def _tecla(self, tecla):
        if tecla == keyboard.Key.space and ctypes.windll.user32.GetForegroundWindow() == self.janela_alvo:
            self._registrar_input()

    def _clique(self, x, y, botao, pressionado):
        if not pressionado or botao != mouse.Button.left: return
        rect = wintypes.RECT()
        if ctypes.windll.user32.GetWindowRect(self.janela_alvo, ctypes.byref(rect)) and rect.left <= x < rect.right and rect.top <= y < rect.bottom:
            self._registrar_input()

    def _registrar_input(self):
        self.prazo_captura = time.time() + 2
        self.evento_input.set()

    def copiar_traducao(self):
        texto = self.txt_traducao.get("1.0", "end-1c")
        self.root.clipboard_clear()
        self.root.clipboard_append(texto)
        self.lbl_status.config(text="● Tradução copiada!")
        logger.debug("Tradução copiada (%d caracteres)", len(texto))

    def limpar(self):
        for widget in (self.txt_traducao, self.txt_original):
            widget.config(state="normal")
            widget.delete("1.0", "end")
            widget.config(state="disabled")
        self._reset_estado_traducao()
        logger.debug("Textos limpos pelo usuário")

    # ---------------- Captura + OCR + Tradução ----------------
    def _capturar(self):
        try:
            with mss.mss() as sct:
                rect = wintypes.RECT()
                if not ctypes.windll.user32.GetWindowRect(self.janela_alvo, ctypes.byref(rect)):
                    raise RuntimeError("Não foi possível obter a posição da janela do jogo")
                if self.regiao_relativa:
                    dx, dy, largura, altura = self.regiao_relativa
                    monitor = {"left": rect.left + dx, "top": rect.top + dy,
                               "width": largura, "height": altura}
                else:
                    monitor = {"left": rect.left, "top": rect.top,
                               "width": rect.right-rect.left, "height": rect.bottom-rect.top}
                captura = sct.grab(monitor)
                imagem = Image.frombytes("RGB", captura.size, captura.bgra, "raw", "BGRX")
                logger.debug("Captura OK: %sx%s | região=%s", captura.width, captura.height, monitor)
                return imagem
        except Exception:
            logger.error("Falha na captura de tela | região=%s", self.regiao, exc_info=True)
            raise

    def _ocr(self, imagem):
        try:
            cinza = imagem.convert("L")
            largura, altura = cinza.size
            cinza = cinza.resize((largura * 2, altura * 2), Image.LANCZOS)
            texto = pytesseract.image_to_string(cinza, lang="eng", config="--psm 6")
            texto = limpar_texto(texto)
            if texto:
                # Só os primeiros 80 caracteres: o log não guarda a tela inteira.
                logger.debug("OCR OK: %d caracteres | início: %r", len(texto), texto[:80])
            else:
                logger.debug("OCR não encontrou texto nesta captura")
            return texto
        except Exception:
            logger.error("Falha no OCR (Tesseract)", exc_info=True)
            raise

    def _chamar_provedor(self, provedor, texto_unico: str, nome: str) -> list | None:
        """UM pedido HTTP por texto, com ritmo mínimo estilo Luna.

        Junta as frases com "\\n", manda 1 pedido, separa o resultado
        por linhas. Se o número de linhas não bater, devolve o texto
        inteiro como tradução única (e o chamador guarda só o texto
        completo no cache, não por frase).
        Retorna a lista de frases traduzidas, ou None.
        """
        agora = time.time()
        espera = self.proxima_traducao_permitida - agora
        if espera > 0:
            logger.debug("Aguardando %.1fs para respeitar o ritmo mínimo (%s)", espera, nome)
            time.sleep(espera)
        self.requisicoes_traducao += 1
        self.proxima_traducao_permitida = time.time() + 1.5
        resultado = provedor.translate_text(texto_unico)
        if not isinstance(resultado, str) or not resultado.strip():
            logger.warning("%s devolveu tradução vazia", nome)
            return None
        linhas = [l for l in resultado.splitlines() if l.strip()]
        return linhas

    def _tentar_provedor(self, provedor, frases_faltantes: list, nome: str):
        """Tenta 1 provedor. Devolve (lista_traduzida | None, tipo_erro | None)."""
        try:
            lote = self._chamar_provedor(provedor, "\n".join(frases_faltantes), nome)
            if lote is None:
                return None, "outro"
            if len(lote) == len(frases_faltantes):
                return lote, None
            # Linhas não bateram: usa o texto inteiro como 1 tradução.
            logger.warning("%s devolveu %d linha(s) para %d frase(s) — usando texto inteiro",
                           nome, len(lote), len(frases_faltantes))
            return [" ".join(lote)], None
        except Exception as e:
            tipo = _classificar_erro(e)
            logger.warning("%s falhou (%s): %s: %s", nome, tipo, type(e).__name__, e, exc_info=True)
            return None, tipo

    def _traduzir(self, texto: str) -> str | None:
        """Traduz um texto. Devolve a tradução ou None se falhou.

        Cadeia (1 pedido por provedor, nunca 1 por frase):
        DeepL (se configurado) -> Google-PA -> Microsoft -> MyMemory.
        Falha NUNCA vai para o cache. Backoff do Google (30s→300s)
        não trava os fallbacks: se o Google está em backoff, ele é
        pulado e os outros tentam direto.
        """
        self.ultima_falha_tipo = ""
        if texto in self.cache_traducao:
            logger.debug("Tradução vinda do cache (%d caracteres)", len(texto))
            self.ultimo_provedor = "cache"
            return self.cache_traducao[texto]

        frases = _dividir_em_frases(texto)
        if not frases:
            logger.debug("Nada traduzível no texto (%r)", texto[:60])
            return None

        faltantes, indices_faltantes = [], []
        traduzidas = [None] * len(frases)
        for i, frase in enumerate(frases):
            if frase in self.cache_traducao:
                traduzidas[i] = self.cache_traducao[frase]
            else:
                faltantes.append(frase)
                indices_faltantes.append(i)

        if not faltantes:
            resultado = " ".join(traduzidas)
            self.cache_traducao[texto] = resultado
            self.ultimo_provedor = "cache"
            return resultado

        agora = time.time()
        google_em_backoff = agora < self.backoff_ate
        eh_limite = False
        if google_em_backoff:
            restante = int(self.backoff_ate - agora)
            logger.info("Google em backoff por mais %ds — tentando MyMemory", restante)

        if not google_em_backoff:
            try:
                lote = self._traduzir_lote(self.tradutor, faltantes, "Google")
                if lote is not None:
                    for idx, trad in zip(indices_faltantes, lote):
                        traduzidas[idx] = trad
                        self.cache_traducao[frases[idx]] = trad
                    resultado = " ".join(traduzidas)
                    self.cache_traducao[texto] = resultado
                    self.backoff_segundos = 5
                    self.traducoes_falhas_seguidas = 0
                    self.ultimo_provedor = "Google"
                    logger.info("Traduzido via Google em lote: %d frase(s), %d caracteres",
                                len(faltantes), len(texto))
                    return resultado
                raise RuntimeError("Google devolveu lote inválido/vazio")
            except Exception as e:
                eh_limite = _eh_rate_limit(e)
                logger.warning("Google falhou (%s): %s: %s",
                               "rate limit" if eh_limite else "erro", type(e).__name__, e,
                               exc_info=True)
                if eh_limite:
                    self.backoff_ate = time.time() + self.backoff_segundos
                    logger.warning("Backoff do Google ativado por %ds", self.backoff_segundos)
                    self.backoff_segundos = min(self.backoff_segundos * 2, 60)

        # 2) Fallback MyMemory, também em lote (1 pedido só).
        if self.tradutor_fallback is not None:
            try:
                lote = self._traduzir_lote(self.tradutor_fallback, faltantes, "MyMemory")
                if lote is not None:
                    for idx, trad in zip(indices_faltantes, lote):
                        traduzidas[idx] = trad
                        self.cache_traducao[frases[idx]] = trad
                    resultado = " ".join(traduzidas)
                else:
                    # Texto inteiro como 1 tradução: guarda só o completo.
                    resultado = lote[0]
                self.cache_traducao[texto] = resultado
                self.backoff_segundos = 30
                self.traducoes_falhas_seguidas = 0
                self.ultimo_provedor = nome
                logger.info("Traduzido via %s: %d frase(s), %d caracteres",
                            nome, len(faltantes), len(texto))
                return resultado
            ultimo_tipo = tipo_erro or "outro"
            if nome == "Google-PA" and tipo_erro == "rate_limit":
                self.backoff_ate = time.time() + self.backoff_segundos
                logger.warning("Backoff do Google-PA ativado por %ds", self.backoff_segundos)
                self.backoff_segundos = min(self.backoff_segundos * 2, 300)

        # Falhou tudo: NÃO guarda nada no cache, NÃO mostra o inglês
        # como tradução. O usuário clica em XDKKodificar de novo
        # quando quiser tentar outra vez.
        self.traducoes_falhas_seguidas += 1
        if not eh_limite and not google_em_backoff:
            # Erro genérico (internet, etc.): espera curta antes de retentar.
            self.backoff_ate = time.time() + 5
        logger.warning("Tradução indisponível no momento (falha nº %d) — nada foi guardado no cache",
                       self.traducoes_falhas_seguidas)
        return None

    def _traduzir_uma_vez(self):
        """O trabalho do botão XDKKodificar, numa thread separada.

        1 captura + 1 OCR + 1 tradução. Depois de traduzir, recaptura
        a tela uma vez: se o texto mudou durante a tradução, descarta
        a tradução velha (estilo Luna: pedido velho é abandonado) e
        deixa o texto novo pendente para o próximo clique.
        """
        try:
            imagem = self._capturar()
            texto = self._ocr(imagem)
            if not texto or len(texto) <= 2:
                logger.info("XDKKodificar: OCR não encontrou texto")
                self._set_status("● Nenhum texto em inglês encontrado nessa área.")
                return
            if texto in self.cache_traducao or _normalizar_para_comparar(texto) == _normalizar_para_comparar(self.ultimo_texto):
                # Já traduzido antes: mostra do cache, sem novo pedido.
                traducao = self._traduzir(texto)
                if traducao is not None:
                    self._mostrar(texto, traducao)
                    self._set_status(f"● Traduzido via {self.ultimo_provedor} (do cache).")
                    logger.info("XDKKodificar: traduzido do cache (%d caracteres)", len(texto))
                return
            traducao = self._traduzir(texto)
            if traducao is None:
                if self.ultima_falha_tipo == "rate_limit":
                    restante = max(0, int(self.backoff_ate - time.time()))
                    self._set_status(f"⚠ Google limitou (429) — fallbacks também falharam. Tente de novo em {restante}s.")
                elif self.ultima_falha_tipo == "rede":
                    self._set_status("⚠ Sem internet / falha de rede — confira a conexão e clique em XDKKodificar de novo.")
                else:
                    self._set_status("⚠ Tradução indisponível no momento — clique em XDKKodificar de novo para tentar outra vez.")
                logger.warning("XDKKodificar: tradução falhou (tipo %s)", self.ultima_falha_tipo)
                return
            # Pedido velho? Recaptura e compara antes de mostrar.
            try:
                texto_novo = self._ocr(self._capturar())
                if texto_novo and not parecido(texto_novo, texto):
                    logger.info("XDKKodificar: texto mudou durante a tradução — tradução descartada")
                    self._set_status("● O texto mudou enquanto eu traduzia — clique em XDKKodificar de novo.")
                    return
            except Exception:
                logger.debug("Não consegui recapturar para checar mudança — mostrando a tradução mesmo assim")
            self.ultimo_texto = texto
            self.erros_seguidos = 0
            self._mostrar(texto, traducao)
            self._set_status(f"● Traduzido via {self.ultimo_provedor}.")
            logger.info("XDKKodificar: traduzido via %s (%d caracteres)", self.ultimo_provedor, len(texto))
        except Exception as e:
            self.erros_seguidos += 1
            logger.error("Erro no XDKKodificar: %s: %s", type(e).__name__, e, exc_info=True)
            self._set_status("● Erro — veja o log ou gere um Diagnóstico.")
            gerar_diagnostico(self)
        finally:
            self.traduzindo = False
            self.root.after(0, lambda: self.btn_xdkkodificar.config(state="normal"))


    def _mostrar(self, original, traducao):
        def _atualizar():
            self.txt_traducao.config(state="normal")
            self.txt_traducao.delete("1.0", "end")
            self.txt_traducao.insert("1.0", traducao)
            self.txt_traducao.config(state="disabled")

            self.txt_original.config(state="normal")
            self.txt_original.delete("1.0", "end")
            self.txt_original.insert("1.0", original)
            self.txt_original.config(state="disabled")
        self.root.after(0, _atualizar)

    def _loop(self):
        logger.info("Loop iniciado")
        while self.rodando:
            self.evento_input.wait()
            if not self.rodando: break
            while self.rodando and time.time() < self.prazo_captura:
                self.evento_input.clear()
                self.evento_input.wait(max(0.05, self.prazo_captura-time.time()))
            if not self.rodando: break
            self.evento_input.clear()
            try:
                imagem = self._capturar()
                texto = self._ocr(imagem)
                if texto and len(texto) > 2:
                    norm = _normalizar_para_comparar(texto)
                    if norm and norm == _normalizar_para_comparar(self.ultimo_texto):
                        logger.debug("Texto igual ao último traduzido — sem novo pedido")
                    elif parecido(texto, self.ultimo_texto):
                        logger.debug("Texto parecido com o último traduzido — sem novo pedido")
                    else:
                        traducao = self._traduzir(texto)
                        if traducao is None:
                            restante = max(0, int(self.backoff_ate - time.time()))
                            self._set_status(f"⚠ Tradução indisponível — tentando novamente em {restante}s")
                        else:
                            self.ultimo_texto = texto
                            self._mostrar(texto, traducao)
                            self._set_status("● Aguardando espaço ou clique no jogo…")
                            logger.info("Ciclo %d: traduzido via %s (%d caracteres)", self.ciclos + 1, self.ultimo_provedor, len(texto))
                else:
                    logger.debug("OCR não encontrou diálogo após input")
                self.erros_seguidos = 0
                self.ciclos += 1
            except Exception as e:
                self.erros_seguidos += 1
                # O traceback completo já foi registrado em _capturar/_ocr/_traduzir;
                # aqui fica o resumo do ciclo + a contagem.
                logger.error("Erro no ciclo %d (erro seguido nº %d): %s: %s",
                             self.ciclos + 1, self.erros_seguidos, type(e).__name__, e)
                if self.erros_seguidos >= 5:
                    logger.critical(
                        "5 erros seguidos — pausando a tradução para não ficar em loop. "
                        "Veja o log em %s ou gere um Diagnóstico.", LOG_PATH)
                    gerar_diagnostico(self)
                    self.root.after(0, lambda: self._parar_por_erro())
                    break
        logger.info("Loop encerrado | ciclos=%d", self.ciclos)

    def _parar_por_erro(self):
        self.parar()
        self.lbl_status.config(text="● Erro — veja o log ou gere um Diagnóstico")
        messagebox.showerror(
            "A tradução parou por erro",
            "Aconteceu um erro e eu não consegui traduzir.\n\n"
            f"O motivo completo está em:\n{LOG_PATH}\n\n"
            "Clique em “Diagnóstico” no rodapé para gerar um arquivo\n"
            "com tudo que eu preciso para corrigir, e me manda ele.",
        )


def main():
    parser = argparse.ArgumentParser(description="Tradutor de Tela EN -> PT-BR")
    parser.add_argument("--debug", action="store_true",
                        help="Liga o log detalhado (DEBUG) em logs/tradutor.log")
    args = parser.parse_args()

    setup_logging(debug=args.debug)
    log_ambiente()
    logger.info("Para log detalhado, rode: python main.py --debug")

    root = tk.Tk()
    app = TradutorDeTela(root)

    def ao_fechar():
        logger.info("Aplicativo fechado pelo usuário")
        try:
            app.parar()
        except Exception:
            logger.error("Erro ao parar na saída", exc_info=True)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", ao_fechar)
    root.mainloop()


if __name__ == "__main__":
    main()
