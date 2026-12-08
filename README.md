# Tradutor de Tela — Inglês → Português Brasileiro em tempo real

Um aplicativo para **Windows 10 / 11** que lê diálogos de visual novels e mostra a tradução numa janela separada.

Ideal para ler jogos, vídeos, sites, PDFs, programas e qualquer coisa que apareça na tela — sem precisar copiar e colar no tradutor.

## Como funciona

1. **Monitora** a janela do jogo selecionada e captura a área do diálogo
2. **Lê o texto** em inglês com OCR (Tesseract)
3. **Traduz** para PT-BR com o Google Tradutor
4. **Mostra** a tradução numa janela separada, sempre por cima das outras

## O que você precisa instalar antes

### 1. Python (só se for rodar pelo código-fonte)
Baixe em https://www.python.org/downloads/ — versão 3.10 ou mais nova.
Na instalação, **marque "Add Python to PATH"**.

> Se você gerar o `.exe` com o `build_exe.bat`, só o computador que vai gerar precisa do Python. Quem for só usar o `.exe` não precisa.

### 2. Tesseract OCR (obrigatório, nos dois casos)
Baixe o instalador para Windows aqui:
https://github.com/UB-Mannheim/tesseract/wiki

Na instalação, marque a opção de adicionar ao PATH. Depois, reinicie o aplicativo.

## Como usar (jeito mais fácil)

1. Baixe / descompacte esta pasta.
2. Clique duas vezes em **`instalar_e_rodar.bat`**.
   Ele instala as dependências sozinho e abre o aplicativo.
3. No aplicativo:
   - Abra o jogo e clique em **Selecionar janela**.
   - Opcionalmente, use **Área do diálogo** para limitar o OCR à caixa de texto.
   - Escolha o idioma de destino e clique em **Iniciar**.
4. Pressione **Espaço** com o jogo ativo ou clique dentro da janela do jogo. O app espera 2 segundos após o último input e então lê e traduz o diálogo.
5. Use **📋 Copiar tradução** para colar o texto onde quiser.

## Como gerar o .exe

1. Rode o **`build_exe.bat`** (ele instala o PyInstaller sozinho).
2. O executável vai aparecer em `dist\TradutorDeTela.exe`.
3. Leve o `.exe` para qualquer PC com Windows — lembrando que o **Tesseract precisa estar instalado** nesse PC também, senão o app avisa que não achou o OCR.

## Dicas para o OCR ler melhor

- Selecione só a área com o texto, em vez da tela inteira — fica mais rápido e mais preciso.
- Texto com contraste bom (letra escura em fundo claro, ou o inverso) é lido melhor.
- Fonte muito pequena pode falhar — aumente o zoom do programa/jogo se der.
- Se a tradução ficar parada, é porque o texto na tela não mudou. O app só retraduz quando o texto muda.

## Arquivos

| Arquivo | Para que serve |
|---|---|
| `main.py` | O aplicativo inteiro |
| `requirements.txt` | Bibliotecas Python usadas |
| `instalar_e_rodar.bat` | Instala tudo e abre o app |
| `build_exe.bat` | Gera o `TradutorDeTela.exe` |
| `README.md` | Este guia |

## Bibliotecas usadas

- `mss` — captura de tela rápida
- `Pillow` — processamento da imagem para o OCR
- `pytesseract` — leitura de texto (OCR)
- `deep-translator` — tradução via Google Tradutor (precisa de internet)
- `pynput` — detecção de espaço e cliques

## Logs — como achar um erro

Tudo que o app faz é registrado em **`logs/tradutor.log`**, na mesma pasta do app (ou do `.exe`).
O arquivo gira sozinho: no máximo 2 MB por arquivo, 5 arquivos antigos guardados.

No aplicativo, no rodapé, tem dois botões novos:

- **📄 Abrir log** — abre uma janela com o log completo, com botões para atualizar, copiar tudo, abrir a pasta e limpar o log.
- **🐞 Diagnóstico** — gera `logs/diagnostico.txt` e copia o conteúdo. Esse arquivo já tem a versão do Python, do Windows, do Tesseract, das bibliotecas, a configuração atual (região, intervalo) e as últimas 80 linhas do log. É só colar (Ctrl+V) quando for pedir ajuda.

Se o app parar sozinho, provavelmente foram 5 erros seguidos — ele pausa para não ficar em loop e avisa. O motivo completo está no log.

Para um log ainda mais detalhado, rode pelo terminal:
```
python main.py --debug
```

O log não guarda o texto inteiro da sua tela — só os primeiros 80 caracteres do OCR, para ajudar a diagnosticar sem expor tudo.

## Solução de problemas

**"Tesseract não encontrado"**
Instale o Tesseract pelo link acima e marque "Add to PATH". Feche o app e abra de novo.

**"Falta uma dependência" / erro ao instalar**
Rode o `instalar_e_rodar.bat` como administrador, ou no terminal:
```
pip install -r requirements.txt
```

**Tradução não aparece / aparece o texto em inglês**
Era o bug corrigido em 08/12/2026: o app fazia 1 pedido ao Google por frase, em rajada, e retraduzia a mesma tela a cada 2 s por causa de 1-2 letras variando no OCR — o Google bloqueava com `TooManyRequests` e o app guardava o inglês no cache como se fosse a tradução.
Agora ele faz 1 pedido em lote por texto, só traduz texto estável em 2 ciclos seguidos, nunca guarda falha no cache, espera com backoff exponencial (5s→60s) quando o Google limita e usa o MyMemory como fallback. Se ainda assim falhar, o status avisa “Tradução indisponível no momento — tentando de novo em Xs” em vez de mostrar o inglês como se fosse PT-BR.
Se aparecer essa mensagem, é só esperar o backoff passar — não precisa reiniciar. Se ela ficar por minutos, veja o log: pode ser internet ou bloqueio prolongado do Google naquele IP.

**O app traduz devagar**
Selecione apenas a caixa de diálogo para reduzir o tempo de OCR. A leitura começa 2 segundos após o último espaço/clique elegível.
