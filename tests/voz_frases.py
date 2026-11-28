"""Gabarito do parser de voz (co/voz_parser.py), vindo do protótipo medido.

Cada frase: (id, fala, intencao, alvo, texto_esperado). alvo None = "atual"/sem alvo.
Nomes de projetos e abas são fictícios.
"""

ESTADO = {
    "projetos": ["LAB", "Atlas", "Portal Norte", "Spline", "Faturamento", "Quíron"],
    "abas": [
        "Teste de conversa", "API", "Migração do banco", "Relatório mensal",
        "Login com Google", "Pipeline Kubernetes", "Ajuste de layout",
    ],
    "grupos": ["Frontend", "Revisão"],
    "agentes": ["Claude", "Codex", "Cursor", "Gemini"],
}

F = [
    # ir_projeto
    ("p01", "Cais, abre o projeto Lab.", "ir_projeto", "LAB", None),
    ("p02", "Cais abre por favor o projeto lab", "ir_projeto", "LAB", None),
    ("p03", "Cais, vai para o projeto Atlas.", "ir_projeto", "Atlas", None),
    ("p04", "Cais, mostra o projeto Portal Norte.", "ir_projeto", "Portal Norte", None),
    ("p05", "Cais, abrir projeto Spline.", "ir_projeto", "Spline", None),
    ("p06", "Ei Cais, me leva para o projeto Faturamento.", "ir_projeto", "Faturamento", None),
    ("p07", "Cais, troca para o projeto Quíron.", "ir_projeto", "Quíron", None),
    ("p08", "Cais, é... abre o, hã, projeto Atlas.", "ir_projeto", "Atlas", None),
    ("p09", "Cais, projeto Portal Norte.", "ir_projeto", "Portal Norte", None),
    ("p10", "Cais, quero ver o projeto Spline, por favor.", "ir_projeto", "Spline", None),
    # ir_aba
    ("a01", "Cais, vai para a aba Teste de conversa.", "ir_aba", "Teste de conversa", None),
    ("a02", "Cais, abre a aba API.", "ir_aba", "API", None),
    ("a03", "Cais, mostra a aba Migração do banco.", "ir_aba", "Migração do banco", None),
    ("a04", "Cais, aba Relatório mensal.", "ir_aba", "Relatório mensal", None),
    ("a05", "Cais, me leva para a aba Login com Google.", "ir_aba", "Login com Google", None),
    ("a06", "Cais, vai pra aba do pipeline Kubernetes.", "ir_aba", "Pipeline Kubernetes", None),
    ("a07", "Cais, foca na aba Ajuste de layout.", "ir_aba", "Ajuste de layout", None),
    ("a08", "Cais, volta para a aba Teste de conversa.", "ir_aba", "Teste de conversa", None),
    ("a09", "Cais, hã, vai para a aba, é, API.", "ir_aba", "API", None),
    # enviar_aba
    ("e01", "Cais, avisa a aba Teste de conversa que o menu que ele está fazendo precisa ser verde.",
     "enviar_aba", "Teste de conversa", "o menu que ele está fazendo precisa ser verde"),
    ("e02", "Cais, manda para a aba API: roda os testes de novo.",
     "enviar_aba", "API", "roda os testes de novo"),
    ("e03", "Cais, diz para a aba Migração do banco que pode aplicar a migration em produção amanhã.",
     "enviar_aba", "Migração do banco", "pode aplicar a migration em produção amanhã"),
    ("e04", "Cais, fala para a aba Login com Google que o botão tem que ficar maior.",
     "enviar_aba", "Login com Google", "o botão tem que ficar maior"),
    ("e05", "Cais, escreve na aba Relatório mensal: inclui o gráfico de receita por trimestre.",
     "enviar_aba", "Relatório mensal", "inclui o gráfico de receita por trimestre"),
    ("e06", "Cais, manda para a aba Ajuste de layout que o espaçamento do cabeçalho está grande demais.",
     "enviar_aba", "Ajuste de layout", "o espaçamento do cabeçalho está grande demais"),
    ("e07", "Cais, avisa o API que a chave nova já está no cofre.",
     "enviar_aba", "API", "a chave nova já está no cofre"),
    ("e08", "Cais, pede para a aba Pipeline Kubernetes verificar os logs do último deploy.",
     "enviar_aba", "Pipeline Kubernetes", "verificar os logs do último deploy"),
    ("e09", "Cais, avisa a aba teste de conversa que eu já revisei e está tudo certo.",
     "enviar_aba", "Teste de conversa", "eu já revisei e está tudo certo"),
    ("e10", "Cais, manda pra aba API que o endpoint de faturas está devolvendo erro quinhentos.",
     "enviar_aba", "API", "o endpoint de faturas está devolvendo erro quinhentos"),
    ("e11", "Cais, responde a aba Migração do banco: sim, pode continuar.",
     "enviar_aba", "Migração do banco", "sim, pode continuar"),
    ("e12", "Cais, avisa a aba Relatório mensal que o prazo mudou para sexta-feira.",
     "enviar_aba", "Relatório mensal", "o prazo mudou para sexta-feira"),
    # nova_conversa
    ("n01", "Cais, nova conversa no projeto Spline.", "nova_conversa", "Spline", None),
    ("n02", "Cais, nova conversa.", "nova_conversa", None, None),
    ("n03", "Cais, abre uma nova conversa no projeto Lab.", "nova_conversa", "LAB", None),
    ("n04", "Cais, nova conversa com o Codex no projeto Atlas.", "nova_conversa", "Atlas", None),
    ("n05", "Cais, começa uma conversa nova no Portal Norte.", "nova_conversa", "Portal Norte", None),
    ("n06", "Cais, cria uma nova conversa com o Gemini.", "nova_conversa", None, None),
    # fechar_aba (sempre confirmar)
    ("f01", "Cais, fecha a aba API.", "fechar_aba", "API", None),
    ("f02", "Cais, fecha esta aba.", "fechar_aba", None, None),
    ("f03", "Cais, fechar a aba Relatório mensal.", "fechar_aba", "Relatório mensal", None),
    ("f04", "Cais, encerra a aba Login com Google.", "fechar_aba", "Login com Google", None),
    ("f05", "Cais, fecha a aba Teste de conversa.", "fechar_aba", "Teste de conversa", None),
    # proxima_atencao
    ("x01", "Cais, próxima que precisa de mim.", "proxima_atencao", None, None),
    ("x02", "Cais, quem precisa de mim?", "proxima_atencao", None, None),
    ("x03", "Cais, vai para a próxima aba que está esperando.", "proxima_atencao", None, None),
    ("x04", "Cais, tem alguém me esperando?", "proxima_atencao", None, None),
    # bordo (alvo = ação)
    ("b01", "Cais, abre o bordo.", "bordo", "abrir", None),
    ("b02", "Cais, fecha o bordo.", "bordo", "fechar", None),
    ("b03", "Cais, mostra o bordo.", "bordo", "abrir", None),
    ("b04", "Ei Cais, esconde o bordo.", "bordo", "fechar", None),
    # alternar_grupo
    ("g01", "Cais, alterna para o grupo Frontend.", "alternar_grupo", "Frontend", None),
    ("g02", "Cais, muda para o grupo Revisão.", "alternar_grupo", "Revisão", None),
    ("g03", "Cais, abre o grupo de abas Frontend.", "alternar_grupo", "Frontend", None),
    # ditado (sem prefixo -> vai para a aba em foco)
    ("d01", "Rode os testes e me diga o resultado.", "ditado", None, "Rode os testes e me diga o resultado."),
    ("d02", "Pode seguir com a implementação, mas não mexe no banco.", "ditado", None,
     "Pode seguir com a implementação, mas não mexe no banco."),
    ("d03", "Explica por que o build quebrou ontem.", "ditado", None, "Explica por que o build quebrou ontem."),
    ("d04", "Abre um pull request com essas mudanças.", "ditado", None, "Abre um pull request com essas mudanças."),
    ("d05", "Casa nova precisa de pintura.", "ditado", None, "Casa nova precisa de pintura."),
    ("d06", "O cais do porto fica perto do projeto.", "ditado", None, "O cais do porto fica perto do projeto."),
    ("d07", "Sim, pode continuar.", "ditado", None, "Sim, pode continuar."),
    ("d08", "Agora troca a cor do botão para azul e roda o lint.", "ditado", None,
     "Agora troca a cor do botão para azul e roda o lint."),
]

# Conjunto "holdout" (escrito depois da 1ª medição, antes de rodar o parser v2 sobre ele):
# frases novas + negativas (ditados que parecem comando ou começam parecido com "Cais").
F_NOVAS = [
    ("h01", "Cais, me mostra o projeto Faturamento.", "ir_projeto", "Faturamento", None),
    ("h02", "Cais, entra no projeto Quíron.", "ir_projeto", "Quíron", None),
    ("h03", "Kais, vai pro Atlas.", "ir_projeto", "Atlas", None),
    ("h04", "Cais, troca pra aba Migração do banco.", "ir_aba", "Migração do banco", None),
    ("h05", "Cais, abre a aba do relatório mensal.", "ir_aba", "Relatório mensal", None),
    ("h06", "Cais, avisa a aba Ajuste de layout que a fonte do título precisa ser maior.",
     "enviar_aba", "Ajuste de layout", "a fonte do título precisa ser maior"),
    ("h07", "Cais, manda para a aba Login com Google: testa no celular também.",
     "enviar_aba", "Login com Google", "testa no celular também"),
    ("h08", "Cais, fala pro API que o servidor de homologação está fora do ar.",
     "enviar_aba", "API", "o servidor de homologação está fora do ar"),
    ("h09", "Cais, nova conversa no projeto Faturamento com o Claude.", "nova_conversa", "Faturamento", None),
    ("h10", "Cais, fecha a aba Ajuste de layout.", "fechar_aba", "Ajuste de layout", None),
    ("h11", "Cais, alguém precisa de mim?", "proxima_atencao", None, None),
    ("h12", "Cais, esconde o bordo.", "bordo", "fechar", None),
    ("h13", "Cais, vai para o grupo Revisão.", "alternar_grupo", "Revisão", None),
    ("h14", "Agora escreve os testes de integração para o módulo de faturas.", "ditado", None,
     "Agora escreve os testes de integração para o módulo de faturas."),
    ("h15", "Cais, pede para a aba Teste de conversa revisar o texto do botão.",
     "enviar_aba", "Teste de conversa", "revisar o texto do botão"),
]
NEGATIVAS = [(f"z{i:02d}", s, "ditado", None, s) for i, s in enumerate([
    "Quais abas estão abertas no projeto Atlas?",
    "Caso o projeto Atlas falhe, me avisa.",
    "Mais uma coisa, abre o projeto Atlas.",
    "Cai o desempenho quando abre a aba API.",
    "Casa de máquinas fica no projeto LAB.",
    "Pode fechar a aba de configurações depois do teste.",
    "Manda o relatório para o time de faturamento.",
    "Vai para a próxima etapa do plano.",
    "Abre o arquivo de configuração do Portal Norte.",
    "Caixa de entrada do projeto LAB está cheia.",
], start=1)]
