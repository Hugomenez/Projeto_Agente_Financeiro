"""Gera o manual do Agente de Gastos em PDF (reportlab).

Uso (num venv à parte com reportlab):
  python docs/gerar_manual.py docs/Manual-Agente-de-Gastos-publico.pdf

Por padrão o manual sai genérico, sem dados pessoais (é o que vai para o GitHub).
Para uma versão pessoal, defina antes as variáveis de ambiente:
  MANUAL_BOT=@seu_bot   MANUAL_PASTA=C:\\...\\agente-gastos   MANUAL_CHAVE=C:\\...\\chave.key
e gere em docs/Manual-Agente-de-Gastos.pdf (ignorado pelo Git).
"""
import os
import sys
from xml.sax.saxutils import escape

BOT = os.getenv("MANUAL_BOT", "@SeuBotDeGastos")
PASTA = os.getenv("MANUAL_PASTA", r"C:\Projetos\agente-gastos")
CHAVE = os.getenv("MANUAL_CHAVE", r"C:\chaves\servidor.key")

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    CondPageBreak, KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate,
    Spacer, Table, TableStyle,
)

OUT = sys.argv[1]

F = r"C:\Windows\Fonts"
pdfmetrics.registerFont(TTFont("Arial", f"{F}\\arial.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Bold", f"{F}\\arialbd.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Italic", f"{F}\\ariali.ttf"))
pdfmetrics.registerFont(TTFont("Mono", f"{F}\\consola.ttf"))
pdfmetrics.registerFont(TTFont("Mono-Bold", f"{F}\\consolab.ttf"))
pdfmetrics.registerFontFamily("Arial", normal="Arial", bold="Arial-Bold", italic="Arial-Italic",
                              boldItalic="Arial-Bold")

INK = colors.HexColor("#1F2933")
MUTED = colors.HexColor("#5B6770")
ACCENT = colors.HexColor("#0F766E")
ACCENT_SOFT = colors.HexColor("#E6F2F1")
CODE_BG = colors.HexColor("#F3F4F6")
RULE = colors.HexColor("#D5DADF")
WARN_BG = colors.HexColor("#FFF7E6")
WARN = colors.HexColor("#B45309")

body = ParagraphStyle("body", fontName="Arial", fontSize=9.8, leading=14, textColor=INK,
                      spaceAfter=6, alignment=TA_LEFT)
small = ParagraphStyle("small", parent=body, fontSize=8.6, leading=11.5, textColor=MUTED, spaceAfter=0)
cell = ParagraphStyle("cell", parent=body, fontSize=9, leading=12, spaceAfter=0)
cellmono = ParagraphStyle("cellmono", parent=cell, fontName="Mono", fontSize=8.8, textColor=ACCENT)
cellhead = ParagraphStyle("cellhead", parent=cell, fontName="Arial-Bold", textColor=colors.white)
h1 = ParagraphStyle("h1", fontName="Arial-Bold", fontSize=17, leading=21, textColor=INK,
                    spaceBefore=4, spaceAfter=8)
h2 = ParagraphStyle("h2", fontName="Arial-Bold", fontSize=11.5, leading=15, textColor=ACCENT,
                    spaceBefore=10, spaceAfter=4)
bullet = ParagraphStyle("bullet", parent=body, leftIndent=12, bulletIndent=2, spaceAfter=3)
codestyle = ParagraphStyle("code", fontName="Mono", fontSize=8.6, leading=11.4, textColor=INK)
title = ParagraphStyle("title", fontName="Arial-Bold", fontSize=28, leading=33, textColor=INK)
subtitle = ParagraphStyle("subtitle", fontName="Arial", fontSize=12.5, leading=17, textColor=MUTED)

W = A4[0] - 4 * cm  # largura útil


def P(text, style=body):
    return Paragraph(text, style)


def esc(s):
    return escape(s)


def m(s):
    """trecho de comando dentro do texto"""
    return f'<font name="Mono" color="#0F766E">{esc(s)}</font>'


def bullets(items):
    return [Paragraph(t, bullet, bulletText="•") for t in items]


def code(text, intro=None):
    t = Table([[Preformatted(text.strip("\n"), codestyle)]], colWidths=[W])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), CODE_BG),
        ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return KeepTogether(([P(intro)] if intro else []) + [t, Spacer(1, 6)])


def note(text, kind="info"):
    bg, fg = (WARN_BG, WARN) if kind == "warn" else (ACCENT_SOFT, ACCENT)
    label = "Atenção" if kind == "warn" else "Dica"
    t = Table([[P(f'<font name="Arial-Bold" color="{fg.hexval().replace("0x", "#")}">{label}:</font> {text}', cell)]],
              colWidths=[W])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), bg),
        ("LINEBEFORE", (0, 0), (0, -1), 3, fg),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return KeepTogether([t, Spacer(1, 8)])


def table(rows, head=("Você escreve", "O que acontece"), widths=(0.42, 0.58), mono_first=True):
    data = [[P(h, cellhead) for h in head]]
    for r in rows:
        data.append([P(esc(r[0]), cellmono) if mono_first else P(r[0], cell)]
                    + [P(c, cell) for c in r[1:]])
    t = Table(data, colWidths=[W * w for w in widths], repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, RULE),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
    ]
    for i in range(2, len(data), 2):
        style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#FAFBFC")))
    t.setStyle(TableStyle(style))
    return [t, Spacer(1, 8)]


def section(num, name):
    return [CondPageBreak(5 * cm), P(f'<font color="#0F766E">{num}.</font> {name}', h1)]


def on_page(c, doc):
    if doc.page == 1:
        return
    c.saveState()
    c.setFont("Arial", 8)
    c.setFillColor(MUTED)
    c.drawString(2 * cm, 1.2 * cm, "Agente de Gastos · Manual de uso")
    c.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"página {doc.page}")
    c.setStrokeColor(RULE)
    c.line(2 * cm, 1.5 * cm, A4[0] - 2 * cm, 1.5 * cm)
    c.restoreState()


s = []

# ---------------- capa
s += [Spacer(1, 5 * cm),
      P("Agente de Gastos", title), Spacer(1, 6),
      P("Manual de uso do bot no Telegram: comandos, exemplos,<br/>orçamento, consultas e solução de problemas", subtitle),
      Spacer(1, 1.2 * cm)]
toc = [
    ("1", "Ligar e desligar o bot"), ("2", "Primeiros passos"), ("3", "Registrar gastos"),
    ("4", "Compras parceladas"), ("5", "Orçamento: salário, fixos, parcelas e economia"),
    ("6", "Limites e alertas"), ("7", "Relatórios"), ("8", "Alterar e apagar"),
    ("9", "Consultar o banco de dados"), ("10", "Backup e cuidados"),
    ("11", "Problemas comuns"), ("12", "Rodar 24h na nuvem (opcional)"), ("13", "Referência rápida"),
]
t = Table([[P(f'<font color="#0F766E"><b>{n}</b></font>', cell), P(name, cell)] for n, name in toc],
          colWidths=[1 * cm, 10 * cm])
t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
                       ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                       ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
s += [t, Spacer(1, 1.5 * cm),
      P("Bot: " + BOT + " · Projeto: agente-gastos (Python + SQLite + Telegram, custo zero)", small),
      P("Versão de novembro/2026", small),
      PageBreak()]

# ---------------- 1
s += section(1, "Ligar e desligar o bot")
s += [P("O bot só responde enquanto o programa estiver rodando no seu PC. Mensagens enviadas "
        "com ele desligado não se perdem: o Telegram guarda por cerca de 24 horas e entrega "
        "quando o bot voltar.")]
s += [P("Início automático com o Windows (como está configurado)", h2),
      P("O bot liga <b>sozinho e escondido</b> quando você entra no Windows, sem terminal. Um vigia "
        "o religa em cerca de 10 segundos se ele cair. Se o PC entrar em suspensão, o bot pausa e "
        "volta sozinho ao acordar. Para controlar, use no terminal, na pasta do projeto:")]
s += table([
    (r".\deploy\iniciar-com-windows.ps1 -Status", "diz se o bot está rodando e mostra as últimas linhas do log"),
    (r".\deploy\iniciar-com-windows.ps1 -Log", "mostra o que o bot está fazendo, ao vivo (Ctrl+C para sair)"),
    (r".\deploy\iniciar-com-windows.ps1 -Reiniciar", "<b>use depois de qualquer mudança no código</b>"),
    (r".\deploy\iniciar-com-windows.ps1 -Parar", "para agora (ele volta no próximo login)"),
    (r".\deploy\iniciar-com-windows.ps1 -Ligar", "liga agora"),
    (r".\deploy\iniciar-com-windows.ps1 -Remover", "desfaz o início automático"),
    (r".\deploy\iniciar-com-windows.ps1", "instala de novo (se tiver removido)"),
], head=("Comando", "O que faz"), widths=(0.5, 0.5))
s += [P(f"As mensagens do bot ficam em {m('data/bot.log')}. A tarefa aparece no Agendador de "
        "Tarefas do Windows com o nome “AgenteGastos”.", small)]
s += [P("Ligar manualmente pelo terminal (sem o início automático)", h2),
      P("Só funciona se o início automático estiver parado ou removido. No terminal do VS Code:")]
s += [code(rf"""
cd {PASTA}
.venv\Scripts\activate
python -m app
""")]
s += [P(f"Quando aparecer {m('Bot no ar. Aguardando mensagens…')}, está pronto.")]
s += [P("Desligar", h2)]
s += bullets([
    f"Clique no terminal onde o bot está rodando e aperte <b>Ctrl+C</b>. Aparece {m('Encerrado.')}",
    "Se demorar, mande qualquer mensagem ao bot no Telegram (ele sai na hora) ou aperte Ctrl+C de novo.",
    "Alternativa: feche o terminal pelo ícone de lixeira do VS Code. Não perde dados.",
])
s += [P("Reiniciar depois de mudanças no código", h2),
      P(f"Sempre que o código do projeto for alterado, rode {m(r'.\deploy\iniciar-com-windows.ps1 -Reiniciar')} "
        f"(ou, se ligou pelo terminal, Ctrl+C e {m('python -m app')}). A cópia que já estava aberta "
        "continua com a versão antiga.")]
s += [note("Só pode haver <b>uma cópia</b> do bot rodando. Se você abrir uma segunda, ela fecha "
           "sozinha com o aviso “O bot já está rodando em outra janela”. Duas cópias fariam o bot "
           "responder tudo em dobro.", "warn")]
s += [CondPageBreak(3 * cm), P("Testar sem Telegram", h2),
      P(f"{m('python -m app sim')} abre um simulador no terminal. Ele usa um banco separado "
        f"({m('data/simulador.db')}), então nada do que você testar ali aparece nos seus dados reais.")]

# ---------------- 2
s += section(2, "Primeiros passos")
s += [P("Configure uma vez o seu orçamento. Mande cada linha como uma mensagem separada:")]
s += [code("""
salario 5200 dia 1                 salário líquido e dia em que cai
fixo aluguel 1500 dia 5            um comando para cada conta fixa
fixo internet 99,90 dia 10
fixo academia 120
parcela geladeira 350 8x nubank    parcela que você já paga: R$ 350, faltam 8
meta 1000                          quanto quer guardar por mês
limite mercado 800                 limites opcionais por categoria
limite total 3000
economia                           mostra a projeção do mês
""")]
s += [P("Depois disso, no dia a dia, basta registrar os gastos avulsos (mercado, uber, farmácia…). "
        f"Mande {m('ajuda')} a qualquer momento para ver a lista de comandos.")]

# ---------------- 3
s += section(3, "Registrar gastos")
s += [P("Escreva uma frase livre com o valor. A ordem das palavras não importa. O que não for "
        "valor, pagamento, cartão ou data vira a descrição do gasto.")]
s += table([
    ("mercado 87,50 crédito nubank", "R$ 87,50 · Mercado · Crédito · Nubank · agora"),
    ("uber 23,90 débito inter ontem", "data de ontem, mesmo horário de agora"),
    ("aluguel 1.500 pix", "1.500 = mil e quinhentos reais"),
    ("pizza R$ 59,90 dinheiro 21:15", "hoje às 21:15"),
    ("farmácia 42 #saude", "força a categoria Saúde"),
    ("presente 150 crédito c6 20/11", "data 20/11 (ano atual)"),
    ("gastei 35 no almoço", "palavras como “gastei”, “no” são ignoradas"),
    ("uber à vista 18 cartão de crédito santander", "“à vista” e “cartão de” são ignorados (aceita até “cartãode”, “decrédito”)"),
])
s += [P("O que o bot reconhece", h2)]
s += table([
    ("Valor", "87,50 · 87.50 · 1.500 · 1.299,90 · R$ 59,90. Se houver dois números, vale o que tem centavos "
              "(“uber 99 23,90” = R$ 23,90)."),
    ("Pagamento", "crédito (cred), débito (deb), pix, dinheiro (espécie), boleto"),
    ("Cartão", "Nubank (nu), Inter (Banco Inter), Itaú, Bradesco, Santander, C6, PicPay, Caixa, BB, XP, "
               "Sicredi, Sicoob, Neon, Next, Original, BTG, Safra, Mercado Pago, PagBank, Will Bank, Digio, "
               "Pan, BMG, Agibank, Banrisul. Outro nome logo depois de crédito/débito "
               "também vale e passa a ser lembrado (“crédito carrefourcard”)."),
    ("Data", "hoje, ontem, anteontem, 25/11, 25/11/2026. Data futura sem ano vira o ano passado."),
    ("Hora", "21:15, 21h15, às 21:15"),
    ("Categoria", "#nome no texto força a categoria"),
], head=("Item", "Formas aceitas"), widths=(0.18, 0.82), mono_first=False)
s += [P("Categorias automáticas", h2),
      P("A categoria é escolhida pela primeira palavra-chave encontrada na descrição:")]
s += table([
    ("Mercado", "mercado, supermercado, atacadão, assaí, carrefour, hortifruti, feira, açougue, sacolão"),
    ("Alimentação", "ifood, restaurante, lanche, pizza, hambúrguer, café, padaria, almoço, jantar, sorvete, "
                    "bar, cerveja, açaí, pão, marmita, churrasco"),
    ("Transporte", "uber, 99, gasolina, combustível, posto, estacionamento, pedágio, ônibus, metrô, "
                   "passagem, ipva, oficina"),
    ("Moradia", "aluguel, condomínio, luz, energia, água, internet, gás, iptu, cemig, copasa"),
    ("Saúde", "farmácia, remédio, consulta, médico, dentista, exame, drogaria"),
    ("Lazer", "cinema, show, viagem, teatro, parque, jogo, ingresso"),
    ("Assinaturas", "netflix, spotify, youtube, prime, disney, hbo, icloud, assinatura"),
    ("Educação", "curso, faculdade, escola, livro, mensalidade"),
    ("Pet", "ração, veterinário, petshop, pet"),
    ("Compras", "roupa, sapato, tênis, shopee, amazon, mercadolivre, magalu, presente"),
    ("Outros", "quando nenhuma palavra é reconhecida"),
], head=("Categoria", "Palavras-chave"), widths=(0.18, 0.82), mono_first=False)
s += [P("O bot aprende", h2),
      P(f"Quando você usa {m('#categoria')}, o bot guarda a primeira palavra da descrição. "
        f"Depois de {m('ração 120 #pet')}, qualquer gasto com “ração” cai em Pet sozinho. "
        f"Um nome que não existe cria uma categoria nova: {m('banho 60 #cachorro')}. "
        f"Mande {m('categorias')} para ver a lista.")]
s += [P("Resposta do bot", h2)]
s += [code("""
Registrado #7
Mercado · R$ 87,50
Mercado · Crédito · Nubank · 25/11 18:40

Mercado no mês: R$ 640,00 de R$ 800,00 (80%)
Mercado: 80% do limite (R$ 640,00 de R$ 800,00). Restam R$ 160,00
""")]
s += [P(f"O número (#7) serve para alterar ou apagar depois. Se você pagar no crédito ou débito sem "
        f"dizer o cartão, o bot lembra: “Sem nome do cartão. Ex: 'crédito nubank'”.", small)]
s += [P("Por áudio", h2),
      P("Grave um áudio no Telegram falando do mesmo jeito que você escreveria. O áudio é transcrito "
        "no seu PC pelo Whisper (grátis) e passa pelo mesmo leitor do texto. Funciona para gastos e "
        "para comandos (“resumo”, “economia”, “alterar último pix”).")]
s += table([
    ("“Mercado, oitenta e sete e cinquenta, crédito Nubank”", "R$ 87,50 · Mercado · Crédito · Nubank"),
    ("“Uber vinte e três e noventa, débito Inter, ontem”", "R$ 23,90 · Transporte · ontem"),
    ("“Televisão, três mil em dez vezes no Nubank”", "compra parcelada: 10x de R$ 300,00"),
    ("“Resumo”", "relatório do mês"),
], head=("Você fala", "O bot entende"), widths=(0.55, 0.45), mono_first=False)
s += bullets([
    "A resposta começa com “Entendi: …” mostrando o que foi transcrito. Se errou, corrija com "
    f"{m('alterar ultimo …')} ou {m('apagar ultimo')}.",
    "Na primeira vez o bot baixa o modelo de voz (cerca de 460 MB) e avisa. Depois, cada áudio "
    "leva de 3 a 8 segundos.",
    f"PC lento? Coloque {m('WHISPER_MODEL=base')} no .env (mais rápido, erra um pouco mais).",
])
s += [P("Pela foto do cupom fiscal", h2),
      P("Mande a foto do cupom fiscal eletrônico (NFC-e) com o <b>QR code inteiro e nítido</b>. O bot lê "
        "o QR code, consulta a página da Sefaz e registra o gasto com a loja, o valor total, a data e "
        "a hora da compra e a forma de pagamento.")]
s += bullets([
    f"<b>Legenda da foto</b> complementa ou corrige: {m('crédito nubank')} (cartão), {m('#casa')} "
    f"(categoria), {m('10x')} (vira compra parcelada). O que estiver na legenda vale mais que o cupom.",
    "O mesmo cupom não é registrado duas vezes: o bot avisa “Esse cupom já foi registrado: #12”.",
    "A categoria vem do nome da loja (Supermercados… vira Mercado, Drogaria… vira Saúde). "
    f"Se errar, use {m('alterar 12 #categoria')}; o bot aprende para as próximas.",
    "Só funciona com cupom que tem QR code (NFC-e). Nota em papel antiga ou recibo sem QR: digite o gasto.",
    f"Se a Sefaz estiver fora do ar ou não mostrar o valor, o bot pede para digitar e guarda a página "
    f"em {m('data/cupons/')} para o leitor ser ajustado.",
])

# ---------------- 4
s += section(4, "Compras parceladas")
s += [P("Escreva o produto, o valor e quantas parcelas (10x, 10 vezes, 10 parcelas). O bot decide se o "
        "valor é o <b>total</b> ou o de <b>cada parcela</b> pelas palavras que você usar:")]
s += table([
    ("tv 3000 crédito nubank 10x", "<b>valor total</b> (sem pista): 10x de R$ 300,00"),
    ("tv total 3000 em 10x · celular 2400 à vista 12x", "<b>valor total</b>: “total”, “à vista”"),
    ("tv 10x de 300 crédito nubank", "<b>valor da parcela</b>: “10x de 300”"),
    ("notebook 329 por mês restando 20x", "<b>valor da parcela</b>: “por mês”, “ao mês”, “mensal”, “cada”"),
    ("iphone 580 faltam 7x crédito inter", "<b>valor da parcela</b>: “restando”, “faltam”, “restantes”"),
    ("parcela geladeira 350 8x nubank", "comando <b>parcela</b>: valor de cada parcela (ou “total” para dividir)"),
    ("parcelas", "lista as parcelas em aberto, quanto falta, o total do mês por cartão e o total ainda a pagar"),
], widths=(0.5, 0.5))
s += bullets([
    "As parcelas contam <b>a partir do mês atual</b> (ou da fatura atual, se a fatura estiver cadastrada). "
    "Com “restando 20x”, a atual é a 1ª das 20.",
    f"“{m('10x de 165')}”: o valor é sempre o que vem depois do “de”. Outros números da frase "
    "(como “próximo vencimento dia 6”) são ignorados.",
    f"Para pôr o cartão num parcelamento já cadastrado, escreva o nome dele e o cartão: "
    f"{m('Celular 15 Pro crédito inter')}. O bot atualiza o parcelamento em vez de registrar um gasto.",
    "A resposta diz como o bot entendeu (“Entendi R$ 329,00 como o valor de cada parcela”) e já mostra "
    "como corrigir se for o contrário.",
    f"Corrigir depois: {m('alterar parcela 1 total 6580')} (divide pelo que falta) ou "
    f"{m('alterar parcela 1 329 por mês')}.",
    "As parcelas não aparecem em “ultimos” nem no “resumo” de gastos: elas entram no orçamento (seção 5).",
])
s += [note("Sem a fatura cadastrada, a 1ª parcela conta no mês da compra. Com “fatura dia 1” (seção 5), "
           "ela conta na fatura em que a compra cai, respeitando o fechamento.")]

# ---------------- 5
s += section(5, "Orçamento: salário, fixos, parcelas e economia")
s += table([
    ("salario 5200 dia 1", "salário líquido e dia em que cai"),
    ("salario dia 5 · salario todo dia 5º", "só o dia (aceita 1°, 1º, “primeiro”, “de todo mês”)"),
    ("salario", "mostra o salário e o dia cadastrados"),
    ("fixo aluguel 1500 dia 5", "cadastra um gasto fixo mensal (o dia é opcional)"),
    ("fixos", "lista os fixos com número e total por mês"),
    ("apagar fixo 3", "remove o fixo #3"),
    ("meta 1000", "quanto você quer guardar por mês"),
    ("economia", "projeção do mês e dos próximos 6 meses"),
])
s += [P("Organizar pela fatura do cartão", h2),
      P("Por padrão, “o mês” é o mês do calendário. Com a fatura cadastrada, <b>tudo passa a seguir a "
        "fatura</b>: cada gasto, parcela, limite, resumo e a economia contam para a fatura em que caem, e o "
        "salário que paga cada fatura é o que cai no mês do vencimento.")]
s += table([
    ("fatura dia 1", "vence todo dia 1 e fecha 7 dias antes (padrão)"),
    ("fatura dia 1 fecha dia 25", "informa também o dia do fechamento"),
    ("fatura", "mostra a fatura atual e a próxima, com as datas"),
    ("fatura desligar", "volta a usar o mês do calendário"),
])
s += [P("Exemplo (como está configurado): vencimento dia 1, fechamento 7 dias antes. Tudo de 25/11 a 25/12 "
        "vai para a <b>fatura de janeiro/2027</b>, paga com o salário de 01/01/2027. A partir de 26/12, o bot "
        "passa sozinho para a fatura de fevereiro. “resumo mes passado” mostra a fatura anterior.", small)]
s += [CondPageBreak(5 * cm), P("Como a economia é calculada", h2)]
s += [code("""
  Salário líquido                 R$ 5.200,00  (todo dia 1)
- Fixos (3)                       R$ 1.719,90
- Parcelas do mês (2)             R$   750,00
- Dia a dia (gastos avulsos)      R$   768,00
= Economia prevista               R$ 2.562,10  (44% do salário)
""")]
s += bullets([
    "<b>Dia a dia</b>: no começo, é o ritmo do mês atual (gasto até hoje ÷ dias passados × dias do mês). "
    "Quando houver meses anteriores com gastos, passa a ser a média dos últimos 3 meses.",
    "<b>Meta</b>: mostra quanto você ainda pode gastar no resto do mês, e por dia, para guardar o valor da meta.",
    "<b>Próximo salário</b>: data e quantos dias faltam.",
    "<b>Próximos 6 meses</b>: economia prevista em cada mês. Ela sobe quando uma parcela acaba, e o bot avisa "
    "(“acabou: Geladeira”).",
])
s += [note("Fixos e parcelas entram sozinhos na conta. <b>Não registre o aluguel também como gasto "
           "avulso</b> (por exemplo “aluguel 1500 pix”), senão ele é contado duas vezes.", "warn")]

# ---------------- 6
s += section(6, "Limites e alertas")
s += table([
    ("limite mercado 800", "limite mensal para a categoria Mercado"),
    ("limite total 4000", "limite para a soma de todos os gastos avulsos do mês"),
    ("limites", "lista os limites com barra de progresso"),
    ("limite mercado", "mostra o limite atual de Mercado"),
    ("limite mercado 0", "remove o limite"),
])
s += [P("A cada gasto registrado, o bot avisa quando a categoria (ou o total) passa de <b>80%</b> "
        "do limite e quando passa de <b>100%</b>, dizendo quanto falta ou quanto passou. "
        "Os limites valem só para gastos avulsos; fixos e parcelas não contam.")]

# ---------------- 7
s += section(7, "Relatórios")
s += table([
    ("resumo", "<b>panorama da fatura atual</b> (ou do mês): gastos por categoria e, dentro de cada "
               "uma, <b>cada item com o seu total</b> (itens com o mesmo nome somados, ex.: “Uber (5x)”); "
               "parcelas uma a uma; fixos; total de gastos; salário; <b>economia em R$ e em %</b>; "
               "projeção até o fechamento; meta; e quanto vai em cada cartão"),
    ("resumo mes passado", "o mesmo panorama da fatura anterior"),
    ("resumo hoje", "só os gastos de hoje"),
    ("resumo semana", "gastos de segunda a domingo da semana atual"),
    ("resumo ano", "ano atual"),
    ("ultimos", "os 10 últimos gastos com número, data, categoria e pagamento"),
    ("economia", "orçamento completo (seção 5)"),
    ("parcelas · fixos · limites", "listas de cada cadastro"),
])

# ---------------- 8
s += section(8, "Alterar e apagar")
s += [P(f"Use {m('alterar')} (ou {m('editar')}, {m('corrigir')}, {m('mudar')}) seguido do item. "
        "<b>Só muda o que você escrever</b>; o resto continua igual. A resposta mostra o antes e o depois.")]
s += table([
    ("alterar 12 95,90", "valor do gasto #12"),
    ("alterar ultimo pix", "forma de pagamento do último gasto (pix remove o cartão)"),
    ("alterar 12 crédito inter", "pagamento e cartão"),
    ("alterar 12 #lazer", "categoria (o bot também aprende a palavra)"),
    ("alterar 12 ontem 20:00", "data e hora"),
    ("alterar 12 padaria", "descrição (a categoria é recalculada)"),
    ("alterar fixo 1 1600", "valor do fixo #1"),
    ("alterar fixo 1 dia 10", "vencimento do fixo"),
    ("alterar parcela 2 380", "valor de cada parcela da #2"),
    ("alterar parcela 2 total 2660", "total que falta pagar (divide pelas parcelas restantes)"),
    ("alterar parcela 2 crédito mercado pago", "cartão da parcela"),
    ("alterar parcela 2 5x", "quantas parcelas faltam, contando este mês"),
    ("alterar parcela 2 inter", "cartão da parcela"),
    ("alterar salario 5500", "salário (o mesmo que “salario 5500”)"),
    ("alterar salario dia 5", "dia do salário"),
    ("alterar meta 1200 · alterar limite mercado 900", "meta e limites"),
])
s += [P(f"Também valem: {m('alterar parcelamento #10 301 por mês')} (“parcelamento” = parcela, “#10” = número 10) e "
        f"{m('excluir registro 4')} (= apagar 4).", small)]
s += [P("Mandar de novo com o mesmo nome também atualiza", h2),
      P(f"{m('fixo aluguel 1600')} altera o aluguel que já existe, em vez de criar outro. "
        f"O mesmo vale para {m('parcela geladeira 350 7x')}.")]
s += [P("Apagar", h2)]
s += table([
    ("apagar ultimo", "apaga o último gasto registrado"),
    ("apagar 12", "apaga o gasto #12"),
    ("apagar fixo 3 · apagar parcela 2", "remove um fixo ou uma parcela"),
    ("salario 0 · meta 0 · limite mercado 0", "remove salário, meta ou limite"),
])
s += [P(f"Os números aparecem em {m('ultimos')}, {m('fixos')} e {m('parcelas')}. "
        f"Um gasto que começa com “trocar” continua sendo gasto: {m('trocar pneu 300 pix')} é registrado normalmente.",
        small)]

# ---------------- 9
s += section(9, "Consultar o banco de dados")
s += [P(f"Todos os dados ficam no arquivo {m('data/gastos.db')} (SQLite), dentro da pasta do projeto.")]
s += [P("Opção 1: dentro do VS Code (recomendado)", h2)]
s += bullets([
    "Abra Extensões (Ctrl+Shift+X), procure <b>SQLite Viewer</b> (Florian Klampfer) e instale.",
    f"Clique em {m('data/gastos.db')} no explorador de arquivos: as tabelas abrem como planilha.",
    "Abre só para leitura, então pode usar com o bot ligado.",
])
s += [P("Opção 2: DB Browser for SQLite", h2),
      P("Programa grátis (sqlitebrowser.org) para filtrar, ordenar, rodar SQL e exportar para CSV/Excel. "
        "SQLite não tem servidor nem senha: “conectar” é só abrir o arquivo.")]
s += bullets([
    "Clique na <b>setinha ao lado de “Abrir banco de dados”</b> e escolha <b>“Abrir banco de dados somente "
    "leitura”</b> (Ctrl+Shift+O). Assim pode usar com o bot ligado sem risco.",
    f"Navegue até {m(PASTA + r'\data')} e abra "
    f"{m('gastos.db')}.",
    "Aba <b>Navegar dados</b>: escolha a tabela (expenses, fixed, installments…) e use os filtros das colunas.",
    "Aba <b>Executar SQL</b>: cole uma consulta (abaixo) e aperte <b>Ctrl+Enter</b> ou F5.",
    "Para ver dados novos que o bot gravou, aperte <b>F5</b> na aba Navegar dados ou reabra o arquivo.",
    "Exportar: menu <b>Arquivo › Exportar › Tabela(s) como arquivo CSV</b> (abre no Excel).",
])
s += [note("Para <b>editar</b> dados pelo DB Browser, desligue o bot, abra no modo normal, faça a mudança, "
           "clique em <b>Escrever modificações</b> (Ctrl+S) e feche o arquivo (Ctrl+F4) antes de ligar o bot. "
           "Prefira corrigir pelo próprio bot (comandos “alterar” e “apagar”).", "warn")]
s += [P("Opção 3: terminal", h2)]
s += [code(intro="O Python já traz um console SQLite. Na pasta do projeto:", text="""
.venv\\Scripts\\python.exe -m sqlite3 data\\gastos.db

sqlite> SELECT id, description, cents/100.0, category FROM expenses ORDER BY id DESC LIMIT 20;
sqlite> .quit
""")]
s += [CondPageBreak(4 * cm), P("Tabelas", h2)]
s += table([
    ("expenses", "gastos avulsos: data (ts_utc), valor (cents), descrição, categoria, pagamento, cartão"),
    ("fixed", "gastos fixos: descrição, valor, categoria, dia de vencimento"),
    ("installments", "parcelas: valor de cada parcela, cartão, mês inicial (start_ym) e quantidade (count)"),
    ("settings", "salário (salario), dia do salário (salario_dia) e meta (meta)"),
    ("limits", "limites mensais por categoria"),
    ("learned", "palavras que o bot aprendeu com #categoria"),
    ("receipts", "cupons fiscais já lidos (chave de acesso e número do gasto), para não duplicar"),
], head=("Tabela", "Conteúdo"), widths=(0.2, 0.8))
s += [note("<b>Valores estão em centavos</b>: 8750 = R$ 87,50. <b>Datas estão em UTC</b>, 3 horas à "
           "frente de Brasília: 2026-11-26T01:30 é 25/11 às 22:30.", "warn")]
s += [P("Consultas úteis (SQL)", h2)]
s += [code(intro="Total por categoria no mês atual, em reais e no horário de Brasília:", text="""
SELECT category, ROUND(SUM(cents)/100.0, 2) AS reais, COUNT(*) AS qtd
FROM expenses
WHERE strftime('%Y-%m', datetime(ts_utc, '-3 hours'))
    = strftime('%Y-%m', 'now', '-3 hours')
GROUP BY category ORDER BY reais DESC;
""")]
s += [code(intro="Gastos por mês:", text="""
SELECT strftime('%Y-%m', datetime(ts_utc, '-3 hours')) AS mes,
       ROUND(SUM(cents)/100.0, 2) AS reais, COUNT(*) AS qtd
FROM expenses GROUP BY mes ORDER BY mes DESC;
""")]
s += [code(intro="Gastos por cartão no mês atual:", text="""
SELECT COALESCE(card, pay_type, 'sem forma') AS cartao,
       ROUND(SUM(cents)/100.0, 2) AS reais
FROM expenses
WHERE strftime('%Y-%m', datetime(ts_utc, '-3 hours'))
    = strftime('%Y-%m', 'now', '-3 hours')
GROUP BY cartao ORDER BY reais DESC;
""")]
s += [code(intro="Lista de gastos com data e valor legíveis:", text="""
SELECT id, datetime(ts_utc, '-3 hours') AS data, description,
       printf('%.2f', cents/100.0) AS reais, category, pay_type, card
FROM expenses ORDER BY ts_utc DESC;
""")]

# ---------------- 10
s += section(10, "Backup e cuidados")
s += bullets([
    f"O banco é um arquivo só: {m('data/gastos.db')}. Para fazer backup, copie esse arquivo "
    "(de preferência com o bot desligado).",
    "Se a pasta estiver num serviço de nuvem (OneDrive, Google Drive), ela já é sincronizada. Se aparecer uma cópia em "
    "conflito do arquivo, desligue o bot antes de resolver.",
    f"O token do bot fica no arquivo {m('.env')}. Ele funciona como uma senha: não compartilhe. "
    f"Se vazar, mande {m('/revoke')} ao @BotFather e coloque o token novo no .env.",
    f"Só os chat ids listados em {m('ALLOWED_CHAT_IDS')} (no .env) usam o bot. Para liberar outra "
    "pessoa, ela manda uma mensagem ao bot, recebe o próprio chat id, e você o acrescenta separado "
    "por vírgula. Cada pessoa tem seus dados separados.",
    f"Para conferir se está tudo certo depois de uma mudança: {m('python -m pytest')}.",
])

# ---------------- 11
s += section(11, "Problemas comuns")
s += table([
    ("O bot responde em dobro", "Há duas cópias rodando (ex.: PC e servidor). Deixe só uma ligada."),
    ("O bot não responde", r"PC desligado ou sem internet. Veja .\deploy\iniciar-com-windows.ps1 -Status e -Log."),
    ("“Seu chat id é …”", "Seu chat id não está em ALLOWED_CHAT_IDS no .env. Cole o número e reinicie."),
    ("“Não achei o valor”", "A mensagem não tem número e não é um comando conhecido. Ex: mercado 87,50 pix"),
    ("Um comando virou gasto", "O bot provavelmente está na versão antiga. Reinicie (Ctrl+C e python -m app). "
                               "Corrija com apagar ultimo."),
    ("Categoria errada", "alterar 12 #categoria certa. O bot aprende a palavra para as próximas vezes."),
    ("Parcela no mês errado", "alterar parcela 2 9x (ajusta quantas faltam a partir deste mês)."),
    ("Ctrl+C demora", "Mande qualquer mensagem ao bot ou feche o terminal pela lixeira."),
    ("Áudio entendido errado", "Fale mais perto do microfone e devagar nos números. Corrija com alterar ultimo."),
    ("“Não achei o QR code”", "Foto mais de perto, QR inteiro, sem reflexo. Ou mande a foto como arquivo."),
    ("Cupom sem valor", "A Sefaz não respondeu. Digite o gasto. A página fica em data/cupons/."),
], head=("Sintoma", "O que fazer"), widths=(0.3, 0.7), mono_first=False)

# ---------------- 12
s += [PageBreak()] + section(12, "Rodar 24h na nuvem (opcional)")
s += [P("Com o bot num servidor, ele fica ligado mesmo com o PC desligado. Os scripts do projeto "
        "funcionam em qualquer servidor Ubuntu. Opções:")]
s += bullets([
    "<b>Oracle Cloud Always Free</b> (grátis, máquina grande): no Brasil só aceita conta de "
    "<b>empresa (CNPJ)</b>. Não preencha dados de empresa que você não tem: a conta pode ser suspensa.",
    "<b>Google Cloud e2-micro</b> (grátis, 1 GB): funciona se o cadastro aceitar pessoa física. "
    "Os scripts usam o modelo de voz mais leve sozinhos.",
    "<b>VPS paga pequena</b> (cerca de R$ 25 a 40/mês: Hetzner, Contabo, Hostinger…): aceita CPF. "
    "Escolha Ubuntu 24.04 e pelo menos 2 GB de memória.",
])
s += [P("O passo a passo abaixo usa a Oracle como exemplo; nos outros, crie a máquina Ubuntu pelo "
        f"painel do provedor e siga do passo 2 (no Google Cloud, use {m('-Usuario')} com o nome da sua chave). "
        f"Antes de enviar, remova o início automático do PC: {m(r'.\deploy\iniciar-com-windows.ps1 -Remover')}.",
        small)]
s += [P("Passo 1: criar a conta e a máquina (uma vez)", h2)]
s += bullets([
    "Crie a conta em <b>oracle.com/cloud/free</b>. Região: <b>Brazil East (São Paulo)</b>. "
    "A região não pode ser trocada depois.",
    "No painel: <b>Compute › Instances › Create instance</b>.",
    "Image: <b>Ubuntu 24.04</b>. Shape: <b>Ampere › VM.Standard.A1.Flex</b> com 2 OCPUs e 12 GB.",
    "Em <b>Add SSH keys</b>, escolha “Generate a key pair” e clique em <b>Save private key</b>. "
    f"Guarde o arquivo (ex: {m(CHAVE)}).",
    "Clique em <b>Create</b>. Quando ficar “Running”, anote o <b>Public IP address</b>.",
    "Se aparecer “Out of capacity”, tente de novo mais tarde ou use 1 OCPU e 6 GB.",
])
s += [P("Passo 2: enviar o bot (uma vez)", h2),
      P("Desligue o bot no PC (Ctrl+C). Na pasta do projeto, no terminal do VS Code:")]
s += [code(rf"""
.\deploy\enviar.ps1 -Servidor 123.45.67.89 -Chave {CHAVE} -ComBanco
""")]
s += bullets([
    f"{m('-ComBanco')} leva o seu banco de dados do PC para o servidor. Use só nesta primeira vez: "
    "depois ele <b>substituiria</b> o banco do servidor (o antigo fica guardado como gastos-antes-do-envio-….db).",
    "Na primeira vez leva de 5 a 10 minutos: instala o Python, as bibliotecas e o modelo de voz, roda "
    "os testes e liga o bot como serviço.",
    "Se o Windows disser que scripts estão desabilitados, rode uma vez: "
    f"{m('Set-ExecutionPolicy -Scope CurrentUser RemoteSigned')}",
])
s += [P("Pronto. O bot agora:", body)]
s += bullets([
    "fica ligado 24 horas e volta sozinho se a máquina reiniciar ou o programa cair;",
    "faz backup do banco todo dia à meia-noite e guarda 30 dias, em ~/agente-gastos/backups.",
])
s += [note("Depois disso, <b>não ligue mais o bot no PC</b>. Duas cópias ligadas (PC e servidor) "
           "disputam as mensagens. O script de envio se recusa a rodar se o bot estiver aberto no PC.", "warn")]
s += [P("Dia a dia com o servidor", h2)]
s += table([
    (r".\deploy\enviar.ps1", "envia o código novo depois de uma mudança e reinicia o bot "
                             "(servidor e chave ficam lembrados)"),
    (r".\deploy\enviar.ps1 -Log", "mostra o que o bot está fazendo, ao vivo (Ctrl+C para sair)"),
    (r".\deploy\enviar.ps1 -Status", "diz se o bot está rodando"),
    (r".\deploy\enviar.ps1 -Parar", "para o bot no servidor"),
    (r".\deploy\enviar.ps1 -Ligar", "liga o bot no servidor"),
    (r".\deploy\enviar.ps1 -BaixarBanco", "traz uma cópia do banco do servidor para data/gastos-servidor.db, "
                                         "para abrir no DB Browser"),
], head=("Comando (no PC)", "O que faz"), widths=(0.42, 0.58))

# ---------------- 13
s += [PageBreak()] + section(13, "Referência rápida")
ref = [
    ("Registrar", "mercado 87,50 crédito nubank · uber 23,90 pix ontem · farmácia 42 #saude"),
    ("Áudio/foto", "fale o gasto num áudio · foto do cupom fiscal com QR code (legenda: crédito nubank)"),
    ("Parcelar", "tv 3000 crédito nubank 10x (total) · parcela geladeira 350 8x nubank (já paga)"),
    ("Orçamento", "fatura dia 1 · salario 5200 dia 1 · fixo aluguel 1500 dia 5 · meta 1000 · economia"),
    ("Listas", "ultimos · fixos · parcelas · limites · categorias"),
    ("Relatórios", "resumo · resumo hoje · resumo semana · resumo mes passado · resumo ano"),
    ("Limites", "limite mercado 800 · limite total 4000 · limite mercado 0"),
    ("Alterar", "alterar 12 95 · alterar ultimo pix · alterar fixo 1 1600 · alterar parcela 2 5x · alterar salario dia 5"),
    ("Apagar", "apagar ultimo · apagar 12 · apagar fixo 3 · apagar parcela 2"),
    ("Ajuda", "ajuda"),
    ("PC", r".\deploy\iniciar-com-windows.ps1 -Status · -Log · -Reiniciar · -Parar · -Ligar · -Remover"),
    ("Terminal", "python -m app (ligar) · Ctrl+C (desligar) · python -m app sim (simulador) · python -m pytest (testes)"),
    ("Servidor", r".\deploy\enviar.ps1 (atualizar) · -Log · -Status · -Parar · -Ligar · -BaixarBanco"),
]
data = [[P(f"<b>{a}</b>", cell), P(esc(b), cellmono)] for a, b in ref]
t = Table(data, colWidths=[W * 0.17, W * 0.83])
t.setStyle(TableStyle([
    ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
    ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ("LEFTPADDING", (0, 0), (-1, -1), 4),
]))
s += [t]

doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm,
                        topMargin=2 * cm, bottomMargin=2.2 * cm,
                        title="Agente de Gastos - Manual de uso", author="Agente de Gastos")
doc.build(s, onFirstPage=on_page, onLaterPages=on_page)
print("ok", OUT)
