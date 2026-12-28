# Guia: rodar o agente no Google Cloud e consultar o banco

Passo a passo para deixar o bot ligado 24 horas em uma máquina virtual (VM) `e2-micro` do
Google Cloud e para consultar os dados. Os comandos são do **PowerShell no Windows**,
rodados na pasta do projeto, salvo quando o texto disser o contrário.

Troque os marcadores pelos seus valores:

| Marcador | O que é |
|---|---|
| `IP_DA_VM` | IP externo da VM, na lista de instâncias |
| `CAMINHO_DO_PROJETO` | Pasta do projeto no seu PC |

> **Não publique** o `.env`, a chave SSH privada, o banco `gastos.db` nem o IP da sua VM.

**Conteúdo**

1. [Como funciona](#1-como-funciona)
2. [Custo](#2-custo)
3. [Conta, projeto e alerta de gasto](#3-conta-projeto-e-alerta-de-gasto)
4. [Chave SSH](#4-chave-ssh)
5. [Criar a VM](#5-criar-a-vm)
6. [Testar o acesso](#6-testar-o-acesso)
7. [Enviar o bot](#7-enviar-o-bot)
8. [Testar no Telegram](#8-testar-no-telegram)
9. [Rotina de uso](#9-rotina-de-uso)
10. [Consultar o banco](#10-consultar-o-banco)
11. [Backup e restauração](#11-backup-e-restauração)
12. [Problemas comuns](#12-problemas-comuns)
13. [Leitura de fotos por IA (opcional)](#13-leitura-de-fotos-por-ia-opcional)

---

## 1. Como funciona

```text
Telegram  <──>  VM no Google Cloud (Ubuntu)
                 ├─ serviço agente-gastos    liga com a VM e reinicia se cair
                 ├─ data/gastos.db           banco SQLite (o oficial)
                 └─ backups/                 cópia diária, guarda 30 dias
                        ▲
                        │ SSH (chave)
                     Seu PC                  envia o código e consulta os dados
```

O bot busca as mensagens no Telegram (*long polling*). Por isso não precisa de site, domínio
nem porta HTTP aberta. **Só uma cópia do bot pode rodar por vez:** depois de subir para a VM,
não ligue mais o bot no PC.

## 2. Custo

O plano grátis do Google cobre **uma** VM `e2-micro` ligada o mês inteiro, desde que:

- a região seja `us-central1`, `us-east1` ou `us-west1`;
- o disco seja **permanente padrão**, com até 30 GB no total;
- a saída de dados fique dentro do limite grátis (cerca de 1 GB por mês).

A tela de criação mostra o preço de tabela da máquina (cerca de US$ 6 por mês). O desconto
entra na fatura: confira em **Faturamento › Relatórios** alguns dias depois. As regras podem
mudar; veja a [página oficial](https://docs.cloud.google.com/free/docs/free-cloud-features).

O swap de 2 GB e os backups do bot ficam dentro do mesmo disco e **não geram custo**.

> **Atenção ao fim do teste grátis.** Conta nova recebe créditos por 90 dias. Antes do fim do
> prazo, clique em **Fazer upgrade** para a conta completa; sem isso, a VM é parada.
> O plano grátis continua valendo depois do upgrade.

## 3. Conta, projeto e alerta de gasto

1. Crie a conta em <https://console.cloud.google.com> e um projeto (ex.: `Agente-Financeiro`).
2. Em **Faturamento**, vincule o projeto a uma conta de faturamento. É obrigatório para criar a VM.
3. Em **Faturamento › Orçamentos e alertas › Criar orçamento**:
   - tipo **Somente alertas**, período **Mensal**, todos os serviços;
   - valor baixo, como R$ 5;
   - alertas em 50%, 90% e 100%, com aviso por e-mail.

O alerta **avisa, mas não bloqueia** a cobrança, e pode atrasar um dia ou mais.

Se o projeto não aparecer na lista do orçamento, ele ainda não está vinculado àquela conta de
faturamento. Vincule e tente de novo, ou use "Todos os projetos".

## 4. Chave SSH

Crie uma chave **só para este servidor** e aperte Enter duas vezes quando ele pedir senha:

```powershell
ssh-keygen -t ed25519 -C agente -f "$HOME\.ssh\agente-gastos"
```

Se ele perguntar `Overwrite (y/n)?`, já existe uma chave com esse nome: responda `n`.

| Arquivo | Uso |
|---|---|
| `agente-gastos.pub` | Pública. É a que vai para o Google Cloud |
| `agente-gastos` | **Privada.** Fica só no seu PC: nunca no Git, OneDrive ou chat |

O texto `agente`, no fim da chave pública, vira o **nome do usuário** na VM.

## 5. Criar a VM

Abra **Compute Engine › Instâncias de VM › Criar instância**. Se pedir, ative a
**Compute Engine API** e aguarde alguns minutos.

| Seção | Configuração |
|---|---|
| **Configuração da máquina** | Nome `agente-gastos`; região `us-central1`; série **E2**; tipo **e2-micro** (núcleo compartilhado); provisionamento **Padrão** |
| **SO e armazenamento › Alterar** | **Ubuntu 24.04 LTS**, **x86/64**; **Disco permanente padrão**; **30 GB** |
| **Proteção de dados** | **Sem backups** |
| **Rede** | HTTP, HTTPS e verificações de integridade **desmarcados** |
| **Observabilidade** | **Desmarque** "Instalar o agente de operações" |
| **Segurança › Gerenciar o acesso** | Acesso por IAM **desmarcado**; **Adicionar item** e cole a chave pública |

O console costuma vir com opções pagas. Confira principalmente:

- **tipo da máquina:** vem `e2-medium`, troque por `e2-micro`;
- **disco:** vem "equilibrado", troque por "padrão";
- **sistema:** não use as versões Minimal (sem o `cron` do backup), Arm64 (não roda na `e2-micro`) nem Pro.

Para copiar a chave pública e colar com Ctrl+V:

```powershell
Get-Content "$HOME\.ssh\agente-gastos.pub" | Set-Clipboard
```

O texto deve começar com `ssh-ed25519` e terminar com `agente`, em uma linha só.

Antes de clicar em **Criar**, o resumo deve mostrar **2 vCPU + 1 GB de memória** e **disco
permanente padrão de 30 GB**, sem linha de snapshots.

## 6. Testar o acesso

Copie o **IP externo** da lista de instâncias:

```powershell
ssh -i "$HOME\.ssh\agente-gastos" agente@IP_DA_VM
```

Na primeira vez, responda `yes`. Se aparecer `agente@agente-gastos:~$`, deu certo. Digite
`exit` para voltar ao PC.

## 7. Enviar o bot

**7.1.** Entre na pasta do projeto e confira os arquivos. Os três resultados devem ser `True`:

```powershell
cd "CAMINHO_DO_PROJETO"
```

```powershell
Test-Path .\deploy\enviar.ps1, .\.env, .\data\gastos.db
```

**7.2.** Libere os scripts só nesta janela do PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

**7.3.** Abra o `.env` com `notepad .env` e acrescente a linha abaixo. A VM tem 1 GB de
memória, e o modelo de voz padrão (`small`) é pesado para ela. O instalador usa `base` sozinho
quando a linha não existe, mas não troca um valor que você já tenha definido. Cada envio substitui
o `.env` da VM pelo **do PC**.

```text
WHISPER_MODEL=base
```

**7.4.** Desligue o bot no PC:

```powershell
.\deploy\iniciar-com-windows.ps1 -Remover
```

```powershell
.\deploy\iniciar-com-windows.ps1 -Status
```

O status deve mostrar `NÃO instalado` e `PARADO`. O `enviar.ps1` também recusa o envio se
encontrar o bot rodando no PC.

**7.5.** Envie o projeto e o banco:

```powershell
.\deploy\enviar.ps1 -Servidor IP_DA_VM -Usuario agente -Chave "$HOME\.ssh\agente-gastos" -ComBanco
```

A primeira vez leva vários minutos. O final esperado é
`Pronto! O bot está rodando no servidor 24h`.

> **Use `-ComBanco` só na primeira vez.** Ele troca o banco da VM pelo do PC. Quem começa do
> zero, sem gastos registrados no PC, não precisa dele.

## 8. Testar no Telegram

1. `resumo`: os gastos antigos devem aparecer.
2. Um áudio curto, como "mercado dez reais no pix". Depois, `apagar ultimo`.
3. Uma foto de cupom fiscal com QR code. A VM fica nos EUA, e a Sefaz do seu estado pode
   recusar o acesso. Se isso acontecer, registre por texto ou ative a [seção 13](#13-leitura-de-fotos-por-ia-opcional).

## 9. Rotina de uso

O script lembra o IP, o usuário e a chave do último envio.

| Comando | O que faz |
|---|---|
| `.\deploy\enviar.ps1` | Envia uma versão nova do código (**sem** `-ComBanco`) |
| `.\deploy\enviar.ps1 -Status` | Mostra se o bot está no ar |
| `.\deploy\enviar.ps1 -Log` | Log ao vivo. Ctrl+C sai sem parar o bot |
| `.\deploy\enviar.ps1 -Parar` | Para o bot |
| `.\deploy\enviar.ps1 -Ligar` | Liga o bot |
| `.\deploy\enviar.ps1 -BaixarBanco` | Traz uma cópia do banco para o PC |

Em cada janela nova do PowerShell, repita o passo 7.2 se o Windows bloquear os scripts.

Se você **parar e ligar** a VM pelo console, o IP pode mudar. Informe o novo uma vez:

```powershell
.\deploy\enviar.ps1 -Servidor IP_NOVO -Status
```

## 10. Consultar o banco

O banco é **SQLite**: um único arquivo, sem usuário, senha ou porta. A proteção é o acesso à VM
pela chave SSH.

| Arquivo | Onde | O que é |
|---|---|---|
| `/home/agente/agente-gastos/data/gastos.db` | VM | **Banco oficial**, usado pelo bot |
| `data\gastos-servidor.db` | PC | Cópia trazida pelo `-BaixarBanco` |
| `data\gastos.db` | PC | Banco antigo, de antes da migração |

| Forma de acesso | Dados | Indicada para |
|---|---|---|
| [10.1 Navegador](#101-ao-vivo-no-navegador) | Ao vivo | Ver e consultar com tela visual |
| [10.2 Terminal](#102-ao-vivo-no-terminal) | Ao vivo | Consulta rápida em SQL |
| [10.3 Cópia no PC](#103-cópia-no-pc-dbeaver-odbc-e-power-bi) | Do último download | DBeaver, ODBC, Excel e Power BI |

As três são só para **consulta**. Para corrigir um gasto, use o Telegram
(ex.: `alterar 12 95,90`).

### 10.1 Ao vivo, no navegador

Instale o [sqlite-web](https://github.com/coleifer/sqlite-web) na VM, **uma vez só**. Ele fica
separado do ambiente do bot:

```powershell
ssh -i "$HOME\.ssh\agente-gastos" agente@IP_DA_VM "python3 -m venv ~/sqliteweb && ~/sqliteweb/bin/pip install -q sqlite-web==0.8.2"
```

Sempre que quiser ver os dados, abra a conexão:

```powershell
ssh -t -L 8080:127.0.0.1:8080 -i "$HOME\.ssh\agente-gastos" agente@IP_DA_VM "~/sqliteweb/bin/sqlite_web -r -x -H 127.0.0.1 -p 8080 ~/agente-gastos/data/gastos.db"
```

Quando aparecer `Running on`, deixe a janela aberta e acesse <http://127.0.0.1:8080>. Clique
na tabela e use **Content** para ver as linhas ou **Query** para rodar SQL. Para encerrar,
Ctrl+C no PowerShell; o bot continua rodando.

- O `-r` abre o banco **só para leitura**. Mantenha essa opção.
- O endereço só existe no seu PC, pelo túnel SSH. **Não abra a porta 8080 no firewall** e não
  troque `127.0.0.1` por `0.0.0.0`: a tela não tem senha.
- O aviso `This is a development server` pode ser ignorado nesse uso.

### 10.2 Ao vivo, no terminal

```powershell
ssh -t -i "$HOME\.ssh\agente-gastos" agente@IP_DA_VM "sqlite3 -readonly -header -column ~/agente-gastos/data/gastos.db"
```

Sem o seu PC, use o botão **SSH** da VM no console do Google Cloud e rode:

```bash
sudo sqlite3 -readonly -header -column /home/agente/agente-gastos/data/gastos.db
```

Digite `.tables` para listar as tabelas e `.quit` para sair.

### 10.3 Cópia no PC (DBeaver, ODBC e Power BI)

```powershell
.\deploy\enviar.ps1 -BaixarBanco
```

- **DBeaver ou DB Browser for SQLite:** abra `data\gastos-servidor.db`.
- **ODBC, Excel e Power BI:** instale o driver SQLite ODBC de 64 bits
  (<http://www.ch-werner.de/sqliteodbc/>, gratuito e de terceiros). Em **Fontes de Dados ODBC
  (64 bits) › DSN de Usuário › Adicionar › SQLite3 ODBC Driver**, aponte para esse arquivo.

O ODBC do SQLite só abre arquivo local, então não conecta direto na VM. Rode o `-BaixarBanco`
de novo para atualizar os dados. Não monte a pasta da VM como unidade de rede: o SQLite não é
feito para isso e o banco pode corromper.

### 10.4 Tabelas

| Tabela | O que guarda |
|---|---|
| `expenses` | Gastos do dia a dia |
| `fixed` | Gastos fixos mensais |
| `installments` | Parcelas |
| `limits` | Limites por categoria |
| `receipts` | Cupons já lidos, para não registrar duas vezes |
| `learned` | Palavras aprendidas para cada categoria |
| `settings` | Configurações numéricas, por chat |
| `fuel` | Litros e km de cada abastecimento |
| `pending` | Fotos lidas pela IA esperando o seu `sim` |

A coluna `cents` está em **centavos**, a `ml` em **mililitros** e a `ts_utc` em **UTC**.

### 10.5 Consultas prontas

Últimos 20 gastos:

```sql
SELECT
    id,
    datetime(ts_utc, '-3 hours') AS data_brasilia,
    description,
    category,
    cents / 100.0 AS valor_reais,
    pay_type,
    card
FROM expenses
ORDER BY ts_utc DESC
LIMIT 20;
```

Total por mês do calendário e categoria (o `resumo` do bot pode usar outro período, como o da
fatura):

```sql
SELECT
    strftime('%Y-%m', ts_utc, '-3 hours') AS mes,
    category,
    COUNT(*) AS quantidade,
    SUM(cents) / 100.0 AS total_reais
FROM expenses
GROUP BY mes, category
ORDER BY mes DESC, total_reais DESC;
```

Abastecimentos:

```sql
SELECT
    e.id,
    datetime(e.ts_utc, '-3 hours') AS data_brasilia,
    e.description,
    e.cents / 100.0 AS valor_reais,
    f.ml / 1000.0 AS litros,
    ROUND(e.cents * 10.0 / f.ml, 3) AS preco_litro,
    f.km
FROM fuel AS f
INNER JOIN expenses AS e
    ON e.id = f.expense_id
ORDER BY e.ts_utc DESC;
```

## 11. Backup e restauração

A VM copia o banco todo dia, à meia-noite de Brasília, para `~/agente-gastos/backups`, e
apaga as cópias com mais de 30 dias. Essas cópias ficam **na mesma máquina**: se a VM for
excluída, elas somem junto. Por isso, traga o banco para o PC toda semana com `-BaixarBanco`.
O arquivo do PC é substituído a cada download.

Para restaurar um backup, primeiro veja as cópias disponíveis:

```powershell
ssh -i "$HOME\.ssh\agente-gastos" agente@IP_DA_VM "ls -lh ~/agente-gastos/backups"
```

Pare o bot:

```powershell
.\deploy\enviar.ps1 -Parar
```

Guarde o banco atual e restaure a cópia, trocando `AAAAMMDD` pela data:

```powershell
ssh -i "$HOME\.ssh\agente-gastos" agente@IP_DA_VM "cd ~/agente-gastos && cp data/gastos.db data/gastos-antes-da-restauracao.db && cp backups/gastos-AAAAMMDD.db data/gastos.db"
```

Ligue o bot e confira com `resumo` no Telegram:

```powershell
.\deploy\enviar.ps1 -Ligar
```

## 12. Problemas comuns

| Sintoma | O que fazer |
|---|---|
| `a execução de scripts foi desabilitada neste sistema` | Rode o passo 7.2 na mesma janela |
| `Permission denied (publickey)` | Confira na VM (**Editar › Chaves SSH**) se a chave pública está salva e termina com `agente`, e se o Login do SO está desativado |
| `Connection timed out` | A VM está desligada ou o IP mudou. Confira na lista de instâncias |
| Bot não responde | Rode `-Status` e depois `-Log` |
| Log com `Outra cópia do bot está rodando` | O bot está ligado também no PC. Rode `iniciar-com-windows.ps1 -Remover` |
| Áudio demora | É esperado na `e2-micro`. Confirme `WHISPER_MODEL=base` no `.env` do PC |
| Cupom sem valor | A Sefaz pode ter recusado o acesso ou mudado a página. Registre por texto e veja o `-Log` |
| Porta 8080 em uso no PC | Troque `-L 8080:` por `-L 8081:` e acesse <http://127.0.0.1:8081> |
| Cobrança inesperada | Em **Faturamento › Relatórios**, agrupe por SKU. Confira tipo da máquina, disco, região e snapshots |
| `A leitura por IA também falhou` | Veja o motivo no `-Log`. `API key not valid`: confira a chave. `HTTP 429`: limite ou faturamento do Gemini |

## 13. Leitura de fotos por IA (opcional)

O QR code e a Sefaz continuam sendo a primeira tentativa, sem custo. O Gemini só é chamado quando
eles não resolvem, e o gasto só é gravado depois do seu `sim`.

**13.1.** Em <https://aistudio.google.com/apikey>, crie uma chave em um projeto **com faturamento
ativo**. No plano gratuito da API, o Google pode usar o conteúdo enviado para melhorar os produtos
dele.

**13.2.** Acrescente no `.env` do PC. Nunca publique essa chave:

```text
GEMINI_API_KEY=sua_chave
```

**13.3.** Envie para a VM:

```powershell
.\deploy\enviar.ps1
```

**13.4.** Mande no Telegram uma foto de comprovante sem QR code, confira os dados e responda `sim`.

| Opção no `.env` | Padrão | Para que serve |
|---|---|---|
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | Troca o modelo |
| `GEMINI_MAX_FOTOS_MES` | `100` | Máximo de fotos por mês, somando todos os usuários. `0` desliga |

**Custo:** estimativa de US$ 0,08 para 100 fotos por mês. Confira os
[preços atuais](https://ai.google.dev/gemini-api/docs/pricing).

**Privacidade:** a foto inteira vai para o Google, e um cupom pode mostrar **CPF**, nome e final do
cartão. O bot remove os metadados (como a localização) e pede à IA para não devolver esses dados,
mas não apaga o que aparece na imagem. Cubra o CPF antes de fotografar, se preferir. Para desligar o
envio, remova a `GEMINI_API_KEY` e envie de novo.
