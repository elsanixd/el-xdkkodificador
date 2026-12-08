# Tradutor de Tela — Inglês → Português Brasileiro (El XDKKodificador)

Um aplicativo para **Windows 10 / 11** que lê o texto em inglês que aparece na sua tela e mostra a tradução em português numa janela separada — **só quando você clica no botão XDKKodificar**. Não há mais tradução automática em loop.

Ideal para ler jogos, vídeos, sites, PDFs, programas e qualquer coisa que apareça na tela — sem precisar copiar e colar no tradutor.

## Como funciona

1. **Captura** a região da tela que você escolher (ou a tela inteira)
2. **Lê o texto** em inglês com OCR (Tesseract)
3. Você clica em **✨ XDKKodificar** — aí ele **traduz** para PT-BR, com 1 pedido só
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
   - Clique em **🖱 Selecionar área** e arraste o mouse sobre a parte da tela que tem o texto em inglês — por exemplo, a legenda de um vídeo ou a janela de um jogo.
   - Ou clique em **🖥 Tela inteira** para traduzir tudo.
   - Clique em **✨ XDKKodificar** sempre que quiser traduzir o que está na tela agora.
4. A tradução aparece na janela. Nada é traduzido sozinho: cada clique é 1 captura + 1 OCR + 1 tradução.
5. Use **📋 Copiar tradução** para colar o texto onde quiser.

## Como gerar o .exe

1. Rode o **`build_exe.bat`** (ele instala o PyInstaller sozinho).
2. O executável vai aparecer em `dist\TradutorDeTela.exe`.
3. Leve o `.exe` para qualquer PC com Windows — lembrando que o **Tesseract precisa estar instalado** nesse PC também, senão o app avisa que não achou o OCR.

## Dicas para o OCR ler melhor

- Selecione só a área com o texto, em vez da tela inteira — fica mais rápido e mais preciso.
- Texto com contraste bom (letra escura em fundo claro, ou o inverso) é lido melhor.
- Fonte muito pequena pode falhar — aumente o zoom do programa/jogo se der.
- Se clicar de novo com o mesmo texto na tela, a tradução vem do cache, sem novo pedido.
- Se o texto mudar enquanto ele traduz, a tradução velha é descartada — clique em XDKKodificar de novo.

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
- `deep-translator` — só para o fallback MyMemory (precisa de internet)
- tradução principal por `urllib` (só Python): Google-PA, Microsoft e DeepL opcional

## Logs — como achar um erro

Tudo que o app faz é registrado em **`logs/tradutor.log`**, na mesma pasta do app (ou do `.exe`).
O arquivo gira sozinho: no máximo 2 MB por arquivo, 5 arquivos antigos guardados.

No aplicativo, no rodapé, tem dois botões novos:

- **📄 Abrir log** — abre uma janela com o log completo, com botões para atualizar, copiar tudo, abrir a pasta e limpar o log.
- **🐞 Diagnóstico** — gera `logs/diagnostico.txt` e copia o conteúdo. Esse arquivo já tem a versão do Python, do Windows, do Tesseract, das bibliotecas, a configuração atual (região, provedores) e as últimas 80 linhas do log. É só colar (Ctrl+V) quando for pedir ajuda.

Se der erro num clique, o motivo completo está no log. O app não fica tentando sozinho.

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
Correção do Luna (08/12/2026): agora só traduz quando você clica em **XDKKodificar** (1 pedido por clique), pelo endpoint Google-PA (`translate-pa.googleapis.com`), com 1 pedido por texto, nunca por frase; se o Google limitar, backoff de 30s→300s e fallbacks em cadeia (Microsoft grátis, depois MyMemory com os nomes de língua corrigidos: `english` → `portuguese brazil`). Nunca guarda falha no cache. O status diz o motivo certo: “Google limitou (429)” é diferente de “Sem internet”.
Se aparecer “Google limitou”, clique de novo depois do tempo do backoff — os fallbacks já tentam sozinhos no mesmo clique. Se ficar por minutos, veja o log.

## Provedores de tradução (ideias do Luna Translator)

Ideias inspiradas no [LunaTranslator](https://github.com/HIllya51/LunaTranslator) (GPLv3), **reescritas aqui com código próprio** — nenhum código dele foi copiado. Atribuição: as ideias de endpoint Google-PA, fila com intervalo forçado, descarte de pedido velho e fallbacks em cadeia vieram da leitura do código dele.

Ordem por clique:
1. **DeepL oficial (opcional)** — só se a variável de ambiente `DEEPL_AUTH_KEY` estiver definida no Windows (conta grátis: 500 mil caracteres/mês, `api-free.deepl.com`).
2. **Google-PA** — endpoint `translate-pa.googleapis.com/v1/translateHtml`, o mesmo do site translate.google.com. Usa uma chave pública compartilhada do cliente web do Google; pode ser limitada, por isso há fallbacks.
3. **Microsoft grátis** — `api.cognitive.microsofttranslator.com`, com assinatura HMAC do app Android (chave pública no código do Luna).
4. **MyMemory** — via `deep-translator`, com os nomes corretos `english` → `portuguese brazil` (o bug era usar `en`/`pt`, que deixava o fallback morto desde a abertura).

Testado em 08/12/2026 a partir deste ambiente: Google-PA e Microsoft traduziram “Hello world, how are you today?” corretamente para PT-BR; MyMemory falhou com `TooManyRequests` nesse teste — é o último fallback, e os dois primeiros já estavam funcionando.
