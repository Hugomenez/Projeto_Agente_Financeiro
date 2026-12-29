# 💸 Agente de gastos (Telegram, custo zero)

Você manda uma frase no Telegram ("mercado 87,50 crédito nubank") e o agente registra
valor, categoria, forma de pagamento, cartão e horário. Também gera resumos e avisa
quando você chega a 80% e 100% do limite mensal de uma categoria.

Python + SQLite + Telegram, sem API paga obrigatória. Só a leitura de foto sem QR code, que é
opcional, usa o Gemini (centavos por mês). Roda no seu PC ou 24 horas por dia na nuvem, dentro
do plano grátis do Google Cloud (que pede cartão no cadastro).

**Documentação:** [Guia do Google Cloud e acesso ao banco](docs/Guia-Google-Cloud.md) ·
[Manual em PDF](docs/Manual-Agente-de-Gastos-publico.pdf)

## 1. Criar o bot (2 minutos)

1. No Telegram, abra o **@BotFather** e envie `/newbot`.
2. Escolha um nome e um usuário (termina em `bot`). Ele devolve um **token**.

## 2. Preparar o projeto (VS Code)

```bash
cd agente-gastos
python -m venv .venv
.venv\Scripts\activate          # Windows  (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env          # Mac/Linux: cp .env.example .env
```

Edite o `.env` e cole o token em `TELEGRAM_BOT_TOKEN=`.

## 3. Rodar

```bash
python -m app
```

Mande qualquer mensagem ao seu bot. Na primeira vez ele responde com o **seu chat id**.
Cole em `ALLOWED_CHAT_IDS=` no `.env` e reinicie. Só quem estiver nessa lista usa o bot.

Quer testar antes, sem Telegram? `python -m app sim` abre um simulador no terminal.

## Comandos

| Você escreve | O que acontece |
|---|---|
| `mercado 87,50 crédito nubank` | registra o gasto |
| `uber 23,90 débito inter ontem` | aceita `ontem`, `anteontem`, `25/11`, `21:15` |
| `farmácia 42 #saude` | força a categoria (e o agente aprende "farmácia") |
| `limite mercado 800` / `limite total 4000` | define limite mensal |
| `limites` / `limite mercado 0` | lista / remove |
| `resumo`, `resumo hoje`, `resumo semana`, `resumo mes passado`, `resumo ano` | relatórios |
| `gastos` / `gastos tudo` | lista cada gasto, dia a dia, com o total |
| `gastos novembro`, `gastos nubank`, `gastos mercado mes passado` | a mesma lista com filtros de período, cartão, pagamento e categoria |
| `ultimos`, `apagar ultimo`, `apagar 12` | histórico e correção |
| `tv 3000 crédito nubank 10x` | parcelado: sem pista, o valor é o **total** (10x de 300) |
| `tv 10x de 300` / `notebook 329 por mês restando 20x` | "10x de", "por mês", "cada", "restando", "faltam": valor **de cada parcela** |
| `alterar parcela 1 total 6580` / `alterar parcela 1 329 por mês` | corrige total ou valor da parcela |
| `salario 5200 dia 5` / `salario dia 1` | salário líquido e/ou dia em que ele cai |
| `orcamento` / `orcamento 40` | sugestão de orçamento: guarda 30% (ou mais) do salário e divide o resto |
| `orcamento aplicar` | transforma a sugestão em meta e limites |
| `fixo aluguel 1500 dia 5` / `fixos` / `apagar fixo 3` | gastos fixos mensais |
| `parcela geladeira 350 8x nubank` / `parcelas` / `apagar parcela 2` | parcela que você já paga: valor de cada uma e quantas faltam (contando a deste mês) |
| `anual ipva 2980 3x fevereiro` / `anuais` / `apagar anual 1` | gasto que se repete todo ano, à vista ou em até 12x (o valor é o total do ano) |
| `gasolina 200 35L km 45200` | abastecimento: litros e km são opcionais. Aceita `5,79/l` ou `40 litros a 3,99 o litro` |
| `abastecimentos` | histórico com preço por litro e consumo em km/l |
| `meta 1000` | meta de economia mensal |
| `economia` | salário − fixos − parcelas − anuais − dia a dia = economia prevista, e os próximos 6 meses |

**Áudio e foto** (grátis e na máquina do bot, menos a leitura por IA):

- 🎤 **Áudio**: fale como escreveria ("mercado oitenta e sete e cinquenta no crédito nubank").
  O Whisper transcreve na própria máquina. Na primeira vez ele baixa o modelo (~460 MB) e cada
  áudio leva alguns segundos. Troque o modelo com `WHISPER_MODEL=base` no `.env` se a máquina for lenta
  (na VM `e2-micro`, use sempre `base`).
- 🧾 **Foto do cupom fiscal (NFC-e)**: o bot lê o QR code e busca loja, valor, data e
  pagamento na Sefaz. A legenda da foto complementa ou corrige: `crédito nubank`, `#casa`.
  O mesmo cupom não é registrado duas vezes. Se a Sefaz não mostrar o valor, a página
  fica salva em `data/cupons/` para ajustar o leitor.
- 📷 **Foto sem QR code** (opcional): com `GEMINI_API_KEY` no `.env`, o Gemini lê nota amassada,
  comprovante ou bomba de combustível. Ele só entra se o QR code ou a Sefaz falharem, e **nada é
  gravado antes do seu `sim`**. Dá para corrigir junto (`sim 45,90`, `sim crédito nubank`) ou
  descartar com `não`. Sem resposta, a foto vence em 24 horas.
  Veja [como ativar](docs/Guia-Google-Cloud.md#13-leitura-de-fotos-por-ia-opcional).

**Consumo (km/l)**: é calculado entre dois registros com km e supõe tanque cheio e um carro só.

**Sugestão de orçamento**: aparece ao cadastrar o salário ou com `orcamento`. A conta é
salário − 30% guardados − fixos − parcelas − anuais = dia a dia, dividido por categoria. A divisão segue a
média dos últimos 3 meses completos. Antes disso, projeta os dias já registrados (mínimo de 14) ou
usa uma divisão padrão. Avisa se houver muito gasto em "Outros". Se o gasto atual não couber, o corte começa pelo que não é essencial. Nada muda até você mandar `orcamento aplicar`.

**Alterar** (só muda o que você escrever, o resto continua igual):

| Você escreve | O que muda |
|---|---|
| `alterar 12 95,90` / `alterar ultimo pix` | valor / pagamento de um gasto |
| `alterar 12 35L km 45200` | litros e km de um abastecimento |
| `alterar 12 crédito inter` / `alterar 12 #lazer` / `alterar 12 ontem 20:00` | cartão / categoria / data |
| `alterar fixo 1 1600` / `alterar fixo 1 dia 10` | valor / vencimento do fixo |
| `alterar parcela 2 380` / `alterar parcela 2 5x` | valor da parcela / quantas faltam |
| `alterar anual 1 3100` / `alterar anual 1 março` | valor total / mês em que começa |
| `alterar salario 5500`, `alterar meta 1200`, `alterar limite mercado 900` | substitui o valor |

Também aceita `editar`, `corrigir` e `mudar`. Mandar `fixo aluguel 1600` ou
`parcela geladeira 350 7x` com um nome que já existe atualiza o cadastro em vez de duplicar.

Fixos, parcelas e gastos anuais entram sozinhos na projeção de economia. Não registre o aluguel
também como gasto avulso, senão ele conta duas vezes.

Só pode rodar **uma cópia do bot por vez**. Se você abrir uma segunda, ela fecha
sozinha com um aviso.

## Onde fica rodando

O bot usa *long polling*: ele só precisa de internet, não de endereço público.
Rode no seu PC ou [na nuvem](#rodar-24h-na-nuvem-google-cloud). O bot só responde enquanto o programa estiver aberto, e as
mensagens enviadas nesse intervalo são entregues quando ele voltar (o Telegram guarda
por cerca de 24 h). O banco é o arquivo `data/gastos.db`: faça cópia de vez em quando.

## Ligar sozinho com o Windows (sem terminal)

```powershell
.\deploy\iniciar-com-windows.ps1            # instala e liga
.\deploy\iniciar-com-windows.ps1 -Status    # está rodando?
.\deploy\iniciar-com-windows.ps1 -Log       # o que o bot está fazendo
.\deploy\iniciar-com-windows.ps1 -Reiniciar # depois de mudar o código
.\deploy\iniciar-com-windows.ps1 -Parar     # para (volta no próximo login)
.\deploy\iniciar-com-windows.ps1 -Remover   # desfaz
```

Cria a tarefa "AgenteGastos" no Agendador de Tarefas: o bot liga escondido quando você
entra no Windows e um vigia o religa em 10 s se ele cair. O log fica em `data/bot.log`.
Só responde com o PC ligado (em suspensão ele pausa e volta sozinho ao acordar).

## Rodar 24h na nuvem (Google Cloud)

O bot roda em uma VM `e2-micro` com Ubuntu 24.04, dentro do plano grátis do Google Cloud.
O passo a passo completo, da criação da conta à consulta do banco, está no
**[Guia do Google Cloud](docs/Guia-Google-Cloud.md)**.

Com a VM criada e o bot do PC desligado, o primeiro envio é:

```powershell
.\deploy\enviar.ps1 -Servidor IP_DA_VM -Usuario agente -Chave "$HOME\.ssh\agente-gastos" -ComBanco
```

Depois de mudar o código, use só `.\deploy\enviar.ps1`. **Não repita o `-ComBanco`**: ele troca
o banco do servidor pelo do PC. Outros: `-Log`, `-Status`, `-Parar`, `-Ligar`, `-BaixarBanco`.

No servidor o bot liga sozinho, reinicia se cair e faz backup diário do banco em
`~/agente-gastos/backups` (30 dias). A partir daí, **não ligue mais o bot no PC**.

Os scripts servem para outros servidores Ubuntu, como uma VPS paga. Só mudam a criação da
máquina e o `-Usuario` (padrão: `ubuntu`).

## Consultar o banco de dados

O banco é um arquivo SQLite. Com o bot na nuvem, há três formas de ver os dados, todas
explicadas no [guia](docs/Guia-Google-Cloud.md#10-consultar-o-banco):

| Forma | Dados |
|---|---|
| No navegador, com `sqlite-web` por túnel SSH | Ao vivo |
| No terminal, com `sqlite3` por SSH | Ao vivo |
| Cópia no PC (`-BaixarBanco`) para DBeaver, ODBC, Excel ou Power BI | Do último download |

## Testes

```bash
python -m pytest
```

## Estrutura

```
app/
  service.py       comandos e respostas (independente de canal)
  parser.py        texto livre -> gasto
  categories.py    categorias e palavras-chave
  reports.py       resumos e alertas de limite
  finance.py       salário, fixos, parcelas e projeção de economia
  speech.py        áudio -> texto (Whisper local) e números falados
  receipt.py       foto do cupom fiscal: QR code + página da Sefaz
  vision.py        foto sem QR code: leitura pelo Gemini (opcional)
  annual.py        gastos anuais (IPVA, seguro, manutenção)
  listing.py       lista detalhada dos gastos, com filtros
  budget.py        sugestão de orçamento a partir do salário
  fuel.py          abastecimento: litros, km e consumo
  db.py            SQLite
  telegram_bot.py  canal Telegram
  cli.py           simulador
deploy/
  enviar.ps1               envia e controla o bot no servidor
  setup.sh                 instala no Ubuntu (chamado pelo enviar.ps1)
  iniciar-com-windows.ps1  início automático no Windows
docs/                      guia do Google Cloud e manual em PDF
tests/
```

Para trocar de canal no futuro (por exemplo WhatsApp), só é preciso escrever um novo
arquivo ao lado de `telegram_bot.py` que chame `handle_message`.
