# Roteiro da apresentação — falas por seção do dashboard

Falas para acompanhar o dashboard (`make dashboard`). Os números são os da Gold real, sem filtro (Pará inteiro), os
mesmos de `08_resultados_gold.md`. **Na tela** diz para onde apontar; o resto é o que se fala. Tempo total previsto:
cerca de 15 minutos (ajustar ao limite da banca).

| Seção | Quem fala | Tempo |
|---|---|---|
| Introdução | Rafael da Cruz Diniz | 3 min |
| Dados e ligações | Rafael da Cruz Diniz | 2 min |
| H1 — Água | Ramon Silva de Souza | 3 min |
| H2 — Esgoto | Thiago Gomes Beltrão Pamplona | 3 min |
| H3 — Prestador de água | Davi Pimentel Costa | 3 min |
| Fechamento e perguntas (aba Municípios para consultas) | Davi Pimentel Costa | 1 min + perguntas |

---

## 1. Introdução — Rafael

**Na tela:** cabeçalho da Introdução e os cinco KPIs.

> Boa tarde. O nosso tema é saúde e saneamento, e a pergunta é simples: no Pará, onde falta saneamento, morrem mais
> bebês depois do primeiro mês de vida?
>
> Olhamos os 144 municípios do estado. No triênio de 2021 a 2023 foram registrados 371.017 nascidos vivos e 1.087
> óbitos pós-neonatais, que são as mortes entre 28 dias e um ano de idade. Isso dá uma taxa de 2,93 óbitos por mil
> nascidos vivos.

**Na tela:** cartão "Por que o componente pós-neonatal".

> Por que pós-neonatal e não a mortalidade infantil inteira? Porque as causas mudam com a idade. Na primeira semana,
> o bebê morre principalmente por causa do parto e da gestação. Depois do primeiro mês, entram as diarreias e as
> infecções, que dependem muito da água e do esgoto da casa. Por isso o desfecho é a pós-neonatal, e a neonatal
> precoce, de 0 a 6 dias, serve de **contraste**: se o saneamento importa, a associação tem que ser mais forte na
> pós-neonatal do que na precoce.

**Na tela:** mapa e ranking (métrica "Taxa pós-neonatal"); depois trocar para "Domicílios sem rede geral de água".

> Aqui está a taxa de cada município. Quanto mais claro o rosa, maior a taxa. No ranking, Santarém Novo aparece no
> topo, com mais de 10 por mil, mas são só 3 óbitos em 293 nascidos vivos: poucos óbitos mudam muito a taxa. Por isso, nas
> hipóteses, a gente sempre compara **taxas agregadas** de grupos de municípios, e não município contra município.
>
> Trocando o mapa para o percentual de domicílios sem rede de água, dá para ver o contraste: o acesso é bem desigual
> pelo estado.

**Na tela:** cartão "Hipóteses" e o KPI "Taxa pós-neonatal" (variação "no Q4 água").

> Testamos três hipóteses, uma para cada pessoa da equipe: água, esgoto e quem presta o serviço de água. E já dá para
> adiantar um sinal: no quarto dos municípios com menos rede de água, a taxa pós-neonatal fica cerca de 12% **abaixo**
> da média do Pará, e não acima. Isso vai aparecer de novo nas hipóteses.

**Na tela:** aviso amarelo de sub-registro.

> Um cuidado importante antes de seguir: os dados são do Registro Civil, que tem **sub-registro** no Norte, ou seja,
> parte dos óbitos e nascimentos não chega a ser registrada. Então tudo aqui é taxa **registrada**, e a leitura é
> descritiva: o projeto vai até a camada Gold, sem testes estatísticos.

---

## 2. Dados e ligações — Rafael

**Na tela:** os quatro KPIs e o diagrama.

> Usamos sete fontes públicas, todas do IBGE e do Ministério das Cidades, nenhuma do DATASUS. São 11 arquivos brutos,
> cerca de 22 MB, guardados exatamente como vieram, byte a byte, na camada Bronze.
>
> O diagrama mostra o caminho: os arquivos brutos à esquerda, as tabelas limpas da Silver no meio, e as duas tabelas
> da Gold à direita, que alimentam o dashboard. As setas verdes são as junções: tudo se liga por uma única chave, o
> código IBGE do município, com sete dígitos. Nome de município nunca entra na junção.

**Na tela:** tabela da chave comum e regras de ligação.

> Quase todas as fontes cobrem os 144 municípios. A exceção é o SINISA, o sistema de saneamento do Ministério das
> Cidades: ele cobre 116. Os outros 28 ficam como "sem informação", e não somem da análise.
>
> Três regras valem para todo o projeto. Primeira: as taxas somam os três anos, óbitos sobre nascidos vivos, vezes
> mil. Segunda: tudo é pelo município de **residência**, não pelo hospital onde a criança nasceu ou morreu. Terceira:
> no Censo usamos só as categorias finais, para não contar o mesmo domicílio duas vezes.
>
> Agora o Ramon apresenta a primeira hipótese, sobre a água.

---

## 3. H1 — Água — Ramon

**Na tela:** cabeçalho com o enunciado e o badge "critério não atendido".

> A primeira hipótese diz que, quanto maior o percentual de domicílios sem rede geral de água, maior a mortalidade
> pós-neonatal, e com uma associação mais fraca na neonatal precoce.
>
> A ideia é que, sem rede, a família usa poço raso, rio ou água da chuva sem tratamento, e depois do primeiro mês o
> bebê passa a ter contato com essa água.

**Na tela:** os dois mapas lado a lado.

> Medimos a exposição pelo Censo 2022: a porcentagem de domicílios que **não** usam a rede geral como forma principal
> de abastecimento. À esquerda está essa porcentagem; à direita, a taxa pós-neonatal. Se a hipótese valesse, os dois
> mapas teriam que se parecer, e eles não se parecem muito.

**Na tela:** barras por quartil.

> Para comparar, dividimos os municípios em quatro quartis de 36, do melhor acesso à água, o Q1, ao pior, o Q4. O
> critério, definido antes de olhar os dados, era: a taxa do Q4 tem que ser maior que a do Q1, e essa diferença tem
> que ser maior que a da neonatal precoce.
>
> O resultado foi o contrário. O Q1 tem 3,03 por mil e o Q4 tem 2,56. A diferença é de **menos 0,48**: o pior quartil
> tem a taxa **menor**. Na neonatal precoce, a diferença é de mais 0,68. Então o critério **não foi atendido**.

**Na tela:** KPIs do topo e dispersão.

> Um detalhe: a maior taxa está no Q2, com 3,50. É o quartil de Belém, que sozinha tem 12% de todos os nascidos vivos
> do estado. Sem Belém, o Q2 cai para 3,02, praticamente igual ao Q1. Na dispersão, cada ponto é um município, e o
> tamanho é o número de nascidos vivos: não aparece uma tendência clara de subida.

**Na tela:** cartão "Leitura".

> Como ler isso? Não dá para dizer que a água não importa. Uma explicação possível é o sub-registro: onde o
> saneamento é pior, os municípios são mais isolados e registram menos óbitos. Isso puxa a taxa para baixo justamente
> onde esperávamos que ela fosse maior. Além disso, o Censo mede a forma de abastecimento, não a qualidade nem a
> regularidade da água.
>
> A próxima etapa, que fica fora do escopo, seria uma correlação de Spearman, uma razão de taxas com intervalo de
> confiança e um modelo de Poisson ou binomial negativa, com controle por renda e urbanização. Passo para o Thiago,
> com o esgoto.

---

## 4. H2 — Esgoto — Thiago

**Na tela:** cabeçalho e os dois mapas.

> A segunda hipótese segue a mesma lógica, agora com o esgoto: quanto maior o percentual de domicílios com
> esgotamento precário, maior a mortalidade pós-neonatal.
>
> Contamos como precário a fossa rudimentar ou buraco, a vala, o despejo direto em rio, lago ou mar, outra forma e o
> domicílio sem banheiro nem sanitário. Isso contamina o solo, os poços e os igarapés, e expõe a criança a fezes e
> parasitas.

**Na tela:** barras por quartil.

> Usamos o mesmo critério da água, com os quartis de esgoto. E aqui o resultado é ainda mais claro, só que no sentido
> contrário: o quartil **menos** precário tem a maior taxa, 3,34 por mil, e o mais precário tem a menor, 2,24. O Q4
> menos o Q1 dá **menos 1,10**. Na neonatal precoce, menos 0,80. O gradiente está **invertido**, e o critério não foi
> atendido.

**Na tela:** KPIs e dispersão.

> De novo, Belém pesa: ela está no quartil menos precário. Mas, mesmo sem Belém, esse quartil cai para 3,04 e continua
> sendo o maior. Então não é só efeito de Belém.
>
> Outra coisa que os dados mostram: água e esgoto não medem a mesma coisa. Só 14 municípios estão no melhor quartil
> dos dois ao mesmo tempo.

**Na tela:** cartão "Leitura".

> A leitura é parecida com a da água. O padrão invertido combina com sub-registro maior onde o saneamento é pior. E o
> Censo não diz se a fossa é bem construída, nem se o esgoto coletado é tratado. A próxima análise seria a mesma da
> água, mais um modelo com as duas exposições juntas. Agora o Davi apresenta a terceira hipótese.

---

## 5. H3 — Prestador de água — Davi

**Na tela:** cabeçalho, mapa dos grupos e rosca.

> A terceira hipótese olha para quem presta o serviço de água. A COSANPA, a companhia estadual, atende a maior parte
> do Pará: são 51 municípios, com mais da metade dos nascidos vivos do estado, como mostra a rosca. A hipótese era que
> os municípios da COSANPA teriam menos acesso à rede e mais mortalidade do que os atendidos por serviço municipal ou
> por empresa privada.
>
> O grupo vem da natureza jurídica do prestador no SINISA 2023. No mapa, cada cor é um grupo. Os 28 municípios sem
> informação no SINISA e o único com mais de um prestador, Breu Branco, aparecem só por transparência: eles não entram
> na comparação.

**Na tela:** as duas barras por grupo.

> Para a hipótese valer, a COSANPA precisava ficar acima dos outros dois grupos nas duas medidas ao mesmo tempo: no
> percentual sem rede e na taxa pós-neonatal.
>
> No acesso, a mediana da COSANPA é de 59% dos domicílios sem rede: pior que o serviço municipal, com 38%, mas
> praticamente igual à empresa privada, com 60%. Na mortalidade, a COSANPA tem a **menor** taxa dos três: 2,91 por
> mil, contra 2,99 do serviço municipal e 3,13 da empresa privada. Então o critério também **não foi atendido**.

**Na tela:** dispersão por grupo.

> Na dispersão, as cores se misturam: não existe um grupo claramente separado dos outros. E tem um fator de
> confusão: a COSANPA reúne os maiores municípios, incluindo Belém. Ou seja, o porte do município se confunde com o
> tipo de prestador.

**Na tela:** cartão "Leitura".

> Duas limitações: o SINISA é autodeclarado e de 2023, e o grupo é institucional, não mede a qualidade do serviço. A
> próxima análise seria um Kruskal-Wallis para o acesso e um modelo de Poisson com o grupo como fator, depois ajustado
> pelo percentual sem rede, para separar "quem presta" de "quanto falta de rede".

---

## 6. Fechamento — Davi

**Na tela:** voltar à Introdução (KPIs e mapa).

> Resumindo: nas três hipóteses, o critério descritivo **não foi atendido**. Nem a falta de água, nem o esgoto
> precário, nem o tipo de prestador mostraram a relação esperada com a mortalidade pós-neonatal registrada.
>
> Mas isso não quer dizer que saneamento não importa. O resultado nulo, aqui, é **inconclusivo**, porque o
> sub-registro do Registro Civil provavelmente é maior justamente nos municípios com pior saneamento, e isso pode
> esconder ou até inverter a associação. Também é uma análise ecológica, por município, sem controle de renda e
> urbanização.
>
> O que o projeto entrega é a base pronta: dados públicos coletados de forma reprodutível, limpos, ligados por
> município e documentados, com o próximo passo de cada hipótese já definido. Obrigado, e ficamos abertos a
> perguntas.

---

## Para as perguntas

- **"Qual município tem a maior taxa?"** → aba **Municípios**: escolher o município na ficha (mostra taxas, diferença
  para o Pará, quartis e o mapa). Abaixo de 1.000 nascidos vivos a ficha avisa que a taxa é instável (48 municípios).
- **"E se tirar os municípios pequenos?"** → botão **Filtros**, "Mínimo de nascidos vivos": os mapas, gráficos e o
  critério recalculam para a seleção, mas os quartis continuam os da Gold.
- **"Por que não usaram o DATASUS?"** → decisão da equipe: só fontes do IBGE e do Ministério das Cidades, com
  coleta por API ou arquivo público; o Registro Civil (SIDRA) tem óbitos por idade e por residência.
- **"Por que taxa agregada e não média dos municípios?"** → a média daria o mesmo peso a um município com 145
  nascidos vivos e a Belém, com 45.770; a taxa agregada soma óbitos e nascidos do grupo inteiro.
- **"O resultado prova que não há relação?"** → não: não houve teste estatístico, o recorte é descritivo e o
  sub-registro pode inverter as associações. A análise seguinte de cada hipótese está no cartão "Leitura".
