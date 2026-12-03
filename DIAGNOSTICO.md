# Diagnóstico do despacho

O status `infeasible` indica que o solver comprovou inviabilidade. Limite de tempo, interrupção e falha numérica são registrados com o status próprio. O despacho usa a demanda, as afluências e a oferta renovável entre `PER_INI` e `PER_FIM`, incluindo as duas horas extremas. O modo de validação limita esse intervalo às primeiras 12 horas. Para as defluências históricas, o modelo conserva a janela anterior a `PER_INI` correspondente ao maior tempo de viagem cadastrado, incluindo a hora inicial.

## Armazenamento elétrico

Em `config.json`, `HABILITA_SAE` controla a participação das baterias. Com `true` (padrão), o despacho considera as unidades de `deck/sistema/sae.yaml`. Com `false`, o estudo ignora o cadastro, considera zero a contribuição de `SAE(código)` nas restrições elétricas e gera o balanço sem carga ou injeção das baterias.

O capítulo 13 do Manual de Metodologia do DESSEM 22 (pp. 97–98, equações 13.1–13.4) representa cada bateria por um estoque de energia e duas potências contínuas. O SIRIUS usa a representação por submercado da seção 7.3. A duração de cada estágio é uma hora. [Manual de Metodologia do DESSEM 22](referencias/DESSEM_ManualMetodologia_22.pdf)

| Grandeza | Cálculo no despacho |
|---|---|
| Energia ao fim da hora (MWh) | Energia inicial da hora + (carga − descarga bruta) × 1 h |
| Injeção na rede (MW) | Descarga bruta × eficiência de descarga |
| Despacho líquido (MW) | Injeção na rede − carga. Um valor negativo indica consumo. |

O arquivo `deck/sistema/sae.yaml` contém o cadastro físico e a condição inicial do SAE. Os limites operativos da seção III.30 do Manual do Usuário do DESSEM 22 (pp. 139–140) ficam na aba `LIM` de `deck/entradas/limites_sae.xlsx`. Cada linha informa o código do SAE (`COD`), a primeira e a última hora de vigência (`DATA_I` e `DATA_F`, datas do Excel, ambas inclusivas), a `UNIDADE` e os valores mínimo e máximo (`LINF` e `LSUP`). Use `MWh` ou `%` da capacidade; na unidade percentual, digite 50 para indicar 50%. A faixa se aplica ao estoque ao fim de cada hora. Fora das vigências, o estoque pode variar de zero à capacidade cadastrada. Para uma reserva terminal, use a última hora nos dois campos de data.

O despacho minimiza o custo do sistema com o SAE no balanço do submercado. A conservação do estoque permanece ativa em todas as etapas de solução. As equações contínuas do manual admitem carga e descarga simultâneas, inclusive quando dissipar energia ajuda a acomodar excedentes. O relatório expõe as duas potências para que essa operação seja identificável. Em restrições elétricas declaradas no projeto, `SAE(código)` representa a injeção líquida em MW.

Na view, **Armazenamento elétrico** apresenta o despacho e o estoque horário por unidade a partir de `sae.xlsx`. O **Balanço energético** agrega carga e injeção por submercado e para o SIN. Na curva **Oferta e demanda**, a demanda atendida pelas demais fontes incorpora o consumo líquido do SAE.

### Dimensionamento do SAE Nordeste para o LRCAP 2026

O cadastro do submercado 3 representa uma oferta de 30 MW no ponto de medição individual (PMI), com início de suprimento em 1º de agosto de 2028, contrato de 15 anos e bonificação locacional de 0%. O horizonte de janeiro de 2026 do projeto pode ser usado como cenário de carga para o dimensionamento. A data contratual é uma premissa comercial.

O dimensionamento adota 136 MWh úteis, retirada máxima de 34 MW e eficiência de ciclo de 90%, incluindo as perdas até o PMI. A unidade entrega 30,6 MW líquidos durante quatro horas (122,4 MWh), frente aos 120 MWh da oferta. Com 24 MW de carga, recupera todo o estoque em 5 h 40 min. No teste isolado de 24 horas com o modelo do projeto, a bateria partiu vazia, carregou 136 MWh nas primeiras seis horas e entregou 30,6 MW em cada uma das quatro horas de acionamento, encerrando o dia vazia.

Os 136 MWh representam capacidade útil a manter ao longo do contrato. O projeto executivo deve dimensionar a capacidade instalada inicial e as reposições conforme as curvas de degradação do fabricante. Adota-se conversor com funcionalidade *grid-forming* disponível inclusive em espera. A comprovação do desempenho dinâmico, da conexão, do licenciamento e, para o produto nacional 2028 A, do conteúdo local depende dos equipamentos, do ponto de conexão e da documentação do empreendimento. [Informe e documentos de referência da EPE](https://www.epe.gov.br/pt/leiloes-de-energia/leiloes/leilao-de-reserva-de-capacidade-na-forma-de-potencia-armazenamento-2026)

## Controles em config.json

### Revisão do código do despacho

| Área | Resultado da revisão |
|---|---|
| Cadastros e configuração | O cadastro define os submercados. Os antigos contadores `SUBMERCADOS` e `REE` serviam apenas à apresentação no terminal. A leitura de planilhas usa Excel diretamente e o horizonte vem de `PER_INI` e `PER_FIM`. |
| Montagem do PL | O corte renovável reportado é a oferta disponível menos a geração despachada. A variável independente `curtail` estava ausente das restrições e da função objetivo. Sua retirada evita 26.040 variáveis Pyomo no mês de 744 horas, considerando os sete submercados e as cinco fontes habilitadas para corte. |
| Execução e diagnóstico | O despacho controla a entrada de RE, RH e folgas por etapa. A tolerância de transferência é aplicada sobre os limites originais, antes do recálculo de engolimento. O HiPO pode usar IPX para refinamento interno mesmo com uma única chamada ao solver por etapa. |
| Cascatas e balanço | O desenho e o arquivo de montantes compartilham o mapa que atravessa UHEs fora da simulação. O balanço do PL usa as ligações diretas entre UHEs simuladas. No cadastro deste estudo, as ligações coincidem. Um estudo que omita uma UHE intermediária exige definir como agregar os tempos de viagem para representar essa ligação no balanço. |
| Relatórios e visualização | Os logs identificam a execução corrente. As planilhas são gravadas após o ótimo final. Se uma execução falhar em uma pasta já usada, as planilhas anteriores podem continuar disponíveis no visualizador. O evento final em `inviab.log` identifica se a execução chegou ao ótimo. |

### Sequência de execução

`SEQUENCIA_EXECUCAO` aceita `SEQUENCIAL` (padrão, inclusive para configurações antigas) e `DIRETO`.

**DIRETO** começa pelo PL completo, com todas as restrições habilitadas para o caso e todas as folgas físicas e operativas penalizadas. Com `HABILITA_FOLGAS_ULTIMO_PL=true`, esse ótimo segue diretamente para os relatórios. Com `false` (padrão), há um segundo PL. No ótimo, o despacho mede a violação líquida de cada linha, com tolerância de 1e-7. Na transferência de uma desigualdade violada para o segundo PL, o novo limite inferior é arredondado para baixo e o superior para cima, por um único passo representável em ponto flutuante na unidade física da linha. O lado satisfeito conserva o limite original. Uma igualdade violada passa a admitir o intervalo entre o limite original e o ajustado. Nos balanços de água e energia, os relatórios finais mostram o desvio utilizado na solução do segundo PL.

Quando executado, o segundo PL remove todas as folgas de relaxação. As definições de custo e seus auxiliares continuam ativos. Os coeficientes e limites de engolimento usados no primeiro PL são mantidos, para que a única mudança física entre as fases seja a incorporação dos desvios medidos.

Para usar a GPU NVIDIA em qualquer sequência, configure `"METODO_LP": "gpu_nvidia"` e
`"SOLVER": "appsi_highs"` em `config.json`. O padrão do estudo continua sendo
`hipo`. No modo NVIDIA, a interface envia `solver=hipdlp` e aplica
`GAP_CONVERGENCIA` à tolerância de otimalidade do PDLP. O presolve e a montagem
Pyomo continuam na CPU.

O interpretador que executa o SIRIUS precisa carregar uma versão do **highspy**
com HiPDLP compilado com `-DCUPDLP_GPU=ON`, compatível com o driver e o CUDA
Toolkit. Compilar apenas o executável de linha de comando não substitui a biblioteca
Python usada pelo APPSI. Antes da montagem, um PL de uma variável, com presolve
desligado, verifica o backend e grava a identificação em `highs.log`. Uma instalação
que informe CPU encerra o modo NVIDIA nessa verificação.
[Compilação CUDA do HiGHS](https://ergo-code.github.io/HiGHS/stable/installation/#Building-HiGHS-with-NVidia-GPU-support) ·
[Aceleração por GPU](https://ergo-code.github.io/HiGHS/dev/guide/gpu/)

**SEQUENCIAL** executa as três primeiras etapas e, quando o caso exige uma solução final sem folgas, também a quarta. A partir da segunda, o solver recebe os valores primais do ótimo anterior.

1. Balanços físicos de água e energia, produção, evaporação, volumes e capacidades máximas, com folgas penalizadas.
2. Inclusão das restrições RE e dos mínimos de geração térmica e renovável.
3. Inclusão das restrições RH, do mínimo de bombeamento, da meta de armazenamento e dos cortes de custo futuro habilitados.
4. Resolução com os ajustes identificados no terceiro ótimo. Cada desigualdade conserva o lado satisfeito. Cada igualdade violada recebe um deslocamento pelo desvio líquido. A tolerância é de 1e-7 na unidade original da linha.

Com `HABILITA_FOLGAS_ULTIMO_PL=true`, os relatórios usam o despacho, os duais e o custo integral das folgas do terceiro ótimo. Os limites permanecem nos valores usados nesse PL. Com `false`, o modelo executa a quarta etapa com os limites ajustados e as folgas removidas.

O HiGHS usa sua escala interna e decide se executa o crossover. A preparação do PL reutiliza os coeficientes da linha para o arredondamento e a escala seletiva. As linhas da FPHA e as restrições RE e RH são reescaladas por potências de dois quando os coeficientes permitem. Os ajustes e custos das folgas são medidos nas unidades originais. Uma etapa sem ótimo encerra a execução e registra o motivo. Os relatórios de despacho são gerados após o ótimo da última etapa da sequência escolhida.

`GAP_CONVERGENCIA` configura as tolerâncias de otimalidade do HiGHS. O estudo usa 0,001.

| Chave | Efeito de `false` |
|---|---|
| `HABILITA_EVAPORACAO` | Zera a vazão evaporada e dispensa a construção da aproximação da área. |
| `HABILITA_ENGOLIMENTO_MAXIMO` | Usa a vazão efetiva de cadastro como limite fixo por máquina. |
| `HABILITA_POLI_JUSANTE` | Usa `CFUGAMED` como cota do canal de fuga e dispensa a leitura das curvas. |
| `HABILITA_AFOGAMENTO_EXPLICITO` | Desliga apenas o piso de afogamento e conserva a interpolação das curvas de jusante. |
| `HABILITA_PERDAS_HIDRAULICAS` | Usa a queda bruta na produção hidrelétrica. |
| `HABILITA_USOS_CONSULTIVOS` | Dispensa a planilha de usos e zera essa contribuição ao balanço. |

`METODO_LP` seleciona o algoritmo de todas as etapas. O padrão é `hipo`. Use `choose` para seleção pelo solver, `ipm` para pontos interiores ou `simplex` para simplex. A evaporação usa uma única reta aplicada ao volume médio horário. A reta passa pela área calculada no volume inicial (zero se a área cadastral calculada for negativa). A inclinação é a derivada da curva de área nesse ponto, limitada antes da montagem para manter a área não negativa entre os volumes mínimo e máximo. O solver obtém os duais diretamente do PL.

## Engolimento máximo por hora

Com `PROD_HIDR="FPHA"`, `HABILITA_ENGOLIMENTO_MAXIMO=true` e `ENGOLIMENTO_POR_CORTES_FPHA=true`, os grupos com grade FPHA usam a envoltória de produção, sem impor nem recalcular um máximo operativo de vazão por máquina. A vazão efetiva continua sendo o limite fixo para os grupos fora da grade. O valor padrão da nova opção é `false`.

No modo por cortes, cada máquina tem potência de referência `P_ref = min(POTEF, PROD_ESP × HEF × QEF)` em MW. HEF é a queda efetiva líquida de cadastro. O novo hiperplano horizontal limita a geração total à soma das potências de referência das máquinas instaladas. Um teto por grupo preserva a distribuição das máquinas em usinas com mais de um grupo. Os demais cortes continuam limitando a produção em função de volume e vazões.

Por grupo e hora, a vazão excedente equivalente é `max(0, Q_grupo − G_grupo × QEF / P_ref)`, em m³/s. No ponto efetivo ela é zero; no patamar de potência de referência, cada m³/s adicional é integralmente penalizado. Fora da queda de referência, o indicador também reflete diferenças de produtividade. A vazão continua integralmente no balanço hídrico como turbinamento. O preço adicional `VERTIMENTO_TURBINA` está em R$/((m³/s)·h). O relatório hidráulico soma a vazão excedente dos grupos por UHE e a composição do objetivo registra o custo em reais.

Ative `HABILITA_ENGOLIMENTO_MAXIMO` para aplicar o cálculo da seção 9.16 do Manual DESSEM 22. O primeiro despacho usa o volume inicial. Os seguintes usam a média dos volumes de início e fim de cada hora. A queda considera o polinômio cota–volume, a cota do canal de fuga e as perdas hidráulicas habilitadas. O cálculo usa as quantidades de máquinas do cadastro vigente durante todo o horizonte.

Para cada grupo ativo, o limite hidráulico de uma máquina é `QEF × (queda líquida / HEF média)^FATOR_ENG`, com a HEF ponderada pelo número de máquinas da usina. O limite do gerador é `POTEF / (PROD_ESP × queda líquida)`. Aplica-se o menor dos dois e zera-se o limite em queda não positiva. Essa conversão de potência usa a queda da iteração, inclusive quando o despacho usa produção constante.

Compare `qtur` com `qmax_eng` em `hidro.xlsx`. Ambos estão em m³/s e o segundo soma os limites efetivamente aplicados às máquinas. Entre etapas do modo sequencial, os limites são recalculados a partir da solução e atualizados para o PL seguinte quando o desvio por UHE/hora supera 0,1 m³/s. O log registra o maior desvio e o número de limites atualizados. Quando executado, o quarto PL recebe tanto os ajustes medidos no terceiro quanto os novos limites de engolimento. A mudança dos limites pode afetar a viabilidade final.

## Polinômios de jusante

`HABILITA_POLI_JUSANTE` aciona a leitura de `deck/sistema/poli_jusante.yaml` independentemente da flag de engolimento. O YAML preserva os índices das famílias do deck, a cota de referência em metros e os trechos em ordem de vazão. A consulta usa a vazão turbinada e acrescenta o vertimento nas UHEs com `VERT_CFUGA`. As contribuições laterais externas do arquivo DESSEM `vazaolateral.csv` ficam fora deste cálculo.

A avaliação segue as seções 9.15.3–9.15.5 do manual. Cada família fornece a cota pelo polinômio do trecho correspondente à vazão. O nível do reservatório imediatamente a jusante determina a interpolação linear entre famílias. Fora das faixas cadastradas, o SIRIUS usa o valor na extremidade mais próxima. Se o reservatório a jusante estiver fora da simulação, usa a família de menor cota de referência. O afogamento explícito limita inferiormente o resultado ao nível de montante da UHE de jusante quando esse nível está disponível. UHEs sem curvas usam `CFUGAMED`.

Com `PROD_HIDR=CONSTANTE`, a produtividade usa a cota de referência durante todo o despacho. Essa cota é calculada com os volumes iniciais e a defluência da hora anterior, assumida zero quando ausente. Onde o vertimento não influencia o canal, a vazão turbinada inicial é estimada limitando a defluência histórica à vazão nominal. No engolimento, a cota é reavaliada com a descarga efetivamente despachada e o volume médio horário a jusante. Em `FPHA`, hiperplanos limitam a geração. O despacho aceita apenas `CONSTANTE` e `FPHA`, e as expressões das restrições hidráulicas e elétricas devem ser lineares nas variáveis de decisão.

Em `hidro.xlsx`, `curva_jusante` indica se a UHE tem curva no YAML. Compare `hjus_referencia_m` com `hjus_operativa_m` (calculada com volume médio a jusante e `q_canal_m3s`) para identificar o efeito do despacho na cota.

### Afogamento explícito

Com as curvas habilitadas, `HABILITA_AFOGAMENTO_EXPLICITO` aplica a seção 9.15.5 às usinas marcadas com `sim` no registro `HIDRELETRICA-CURVAJUSANTE-AFOGAMENTO-EXPLICITO-USINA` de `polinjus.csv`. A cota efetiva é o maior valor entre a cota interpolada e o nível de montante do reservatório imediatamente a jusante. A diferença reduz a queda bruta usada no cálculo. No modo de produção constante, o ajuste da produtividade ocorre na condição inicial. O engolimento habilitado usa o ajuste horário.

Em `hidro.xlsx`, filtre `afogamento_habilitado` e examine `correcao_afogamento_m`. Um valor positivo informa, em metros, quanto o piso elevou a cota do canal. Zero indica que a curva já estava no nível de jusante ou acima dele. Uma célula vazia indica tratamento desligado para aquela UHE ou ausência de nível do reservatório a jusante. As colunas `hjus_sem_afogamento_m` e `nivel_reservatorio_jusante_m` permitem reproduzir a comparação. Para comparar dois despachos, altere apenas `HABILITA_AFOGAMENTO_EXPLICITO`.

## Função de produção aproximada por hiperplanos

`PROD_HIDR = "FPHA"` ativa, para as UHEs listadas em `grade` de `deck/sistema/dados_fpha.yaml`, a aproximação das seções 9.15.10–9.15.12 do Manual DESSEM 22. As demais UHEs usam a mesma produtibilidade do modo `CONSTANTE`, calculada com o volume inicial, a cota de jusante de referência e as perdas habilitadas. A geração total de uma UHE com FPHA, em MW, fica abaixo de cada plano `g0 + gV × Vmedio + gQ × Qtur + gL × Qlateral`. O balanço elétrico recebe a geração dos grupos nos respectivos submercados. Cada grupo respeita a potência instalada e um limite de produtividade por vazão própria. Uma UHE sem máquinas gera zero.

A seleção inicial usa a categoria de reservatório com usina geradora do ONS. Bocaina, São Jerônimo, Pai Querê e Cubatão foram incluídas pelo cadastro local de regulação mensal, volume útil positivo e máquinas cadastradas. A documentação do Novomodelo complementa a referência metodológica do DESSEM. [Cadastro de reservatórios do ONS](https://dados.ons.org.br/dataset/reservatorio) · [Hidrelétricas no Novomodelo](https://modelossetoreletrico.org.br/docs/entities/generation/hydro-plants/).

Os cortes ficam em `deck/sistema/cortes_fpha.json`. Com `REUTILIZAR_CORTES_FPHA = true`, o modelo compara a assinatura dos parâmetros numéricos que definem a grade e a FPH e confere a integridade dos coeficientes. Se o arquivo faltar, estiver ilegível ou a assinatura diferir, recalcula o conjunto e substitui o arquivo após concluir a gravação. Com `false`, recalcula na montagem do modelo. Os demais modos de produção dispensam a leitura dos dados e cortes da FPHA.

**Construção da superfície.** São amostrados a cota de montante, o canal de fuga, as perdas habilitadas e a produtividade específica de cadastro. A construção fixa o remanso e o afogamento no nível inicial do reservatório a jusante. A grade em `deck/sistema/dados_fpha.yaml` declara `nv` e `nq` por código de usina. Todas usam cinco pontos de vazão. Reservatórios usam os dois extremos físicos do volume. A grade de turbinamento vai de zero à vazão nominal ou, com engolimento habilitado, ao teto obtido pelas capacidades de turbina e gerador. O SIRIUS calcula as faces superiores da envoltória e ajusta seu fator multiplicativo por mínimos quadrados em 30 pontos da janela.

**Vazão lateral.** As MLTs mensais por posto estão em `deck/sistema/mlt.yaml`, extraídas de `mlt.dat`. Belo Monte (288) e Pimental (314) também usam a grade de dois volumes e cinco vazões. Conforme o arquivo de referência `vazaolateral.csv`, a vazão de canal de Belo Monte soma seu turbinamento e vertimento, a defluência de Pimental e 7% da vazão incremental do posto 314. Pimental usa os fatores do próprio cadastro. A seção opcional `influencias` permite especificar fatores de turbinamento e vertimento e contribuições de outras usinas por defluências e incrementais. A faixa de ajuste lateral vai até duas vezes a MLT do posto, usando o maior mês do horizonte, ou até a vazão nominal para posto sem MLT positiva. A secante utiliza o trecho decrescente da produção. A extensão linear das faces admite geração zero durante cheias em todo o domínio de vazões do PL. Essa extensão pode superestimar a geração sob vertimento alto.

**Engolimento e conferência.** Quando os cortes e as curvas de jusante estão ativos, o despacho atualiza separadamente as aproximações locais dos limites de turbina e gerador em função da vazão de canal e do volume médio. Após cada solução, compara o limite aplicado ao limite hidráulico exato e mantém a tolerância de 0,1 m³/s por UHE/hora. Em `hidro.xlsx`, `fpha_envoltoria_mw` é o menor dos cortes no ponto despachado e `fph_exata_mw` reavalia a hidráulica com os volumes e vazões da solução. `desvio_envoltoria_mw` mede o erro da aproximação. `desvio_geracao_fpha_mw` inclui também o efeito de operar abaixo dos cortes e dos limites de potência. Valores positivos indicam superestimativa em relação à FPH exata.

## Como interpretar o diagnóstico físico

O SIRIUS usa um fator monetário fixo de 1.000 R$ por unidade de custo do PL. A FCF já entra em mil R$ com coeficiente unitário no objetivo. O CMO é exportado em R$/MWh e o dual da meta final em R$/hm³. Os balanços e a meta mantêm fator de linha unitário. O valor da água na planilha conserva a convenção de sinal oposta ao dual da meta.

O capítulo [LP Layout and Scaling, §§2.1–2.3](https://github.com/ons-ccee-epe/novomodelo-docs/blob/c7ab3c08eb758c8d93c7aba7ef7b8c1d2801032e/src/content/docs/math/lp-layout-and-scaling.md) descreve uma passagem global de escala geométrica por colunas e depois por linhas. O SIRIUS usa escalonamento seletivo de linhas, cortes e colunas de folga. Em uma medição anterior com o corte fixo de 1e-5, no despacho das primeiras 12 horas de janeiro de 2026, o último PL apresentou coeficientes não nulos em módulo entre 1,0052 × 10⁻⁵ e 1.263,19. Em uma cópia numérica dessa matriz, a passagem geométrica adicional produziu extremos de 0,002584 e 386,95. Essa comparação mede a dispersão dos coeficientes. O efeito sobre o tempo de solução exige resolver também a formulação alternativa.

Na matriz das restrições, o despacho soma as contribuições da mesma variável e zera coeficientes constantes com módulo estritamente abaixo de um passo de precisão (ULP) do maior coeficiente em módulo, limitado à precisão de 1,0 na unidade escalada da linha. O teste também vale para as secantes de engolimento recalculadas entre etapas. A transferência de desvios usa a linha já arredondada, em unidades físicas. O limiar se aplica aos multiplicadores das variáveis na matriz. Os limites pequenos permanecem na unidade da linha, inclusive o teto de corte renovável. O objetivo chega ao solver em mil R$. Custos e limites pequenos podem aparecer no diagnóstico de magnitude do HiGHS.

As restrições RH e RE usam seu `CUSTO_FOLGA`. Para limites operativos sem custo individual, o valor vem de `FOLGA_OPERATIVA` em `deck/sistema/penalidades.yaml`. A penalidade física multiplica o maior custo entre déficit, folga operativa padrão e custos individuais ativos (com piso de R$ 1) por `FATOR_FOLGA_FISICA`. Ela se aplica aos balanços, à evaporação, aos limites de volume e meta final, ao engolimento e a todas as linhas da FPHA, incluindo potência instalada. Desvios de armazenamento em hm³ são divididos por 0,0036 para obter o equivalente em m³/s durante uma hora. Para os cortes de custo futuro, a penalidade é o desvio em reais multiplicado pelo fator, revertendo a escala numérica de cada corte. Os domínios das variáveis, os limites numéricos de cadastro do modelo e a ausência de equipamentos ou fontes desabilitadas continuam definindo o espaço de decisão.

Em `inviab.log`, os eventos `etapa` identificam a ordem, o método e o término. Cada `violacao` informa a linha do PL, o lado, os limites antes e depois do ajuste e seu custo. O evento `penalidades_relaxacao` separa os custos físicos e operativos do terceiro despacho. O evento `parcelas_objetivo` informa as penalidades do despacho final. Nos relatórios, as colunas de água e energia adicionada ou retirada incluem o ajuste fixo e o desvio líquido adicional dos balanços. Em `hidro.xlsx`, compare `qevap` com `qevap_calculada` para identificar o ajuste de evaporação.

## Janeiro de 2026

O evento `falta_minima_cabeceira` estima a falta mínima de água nas cabeceiras com os dados originais, antes de qualquer ajuste.

Com as entradas examinadas, duas usinas sem aportes de montante, desvio ou bombeamento já demonstram a inviabilidade física. A tabela usa um cálculo favorável ao armazenamento: descarga zero e, a cada hora, a **menor** evaporação possível na faixa de volume operacional. Mesmo nesse cenário o volume mínimo é atingido e falta água.

| UHE | Menor evaporação (m³/s) | Primeira hora abaixo do mínimo | Limite inferior da água faltante no mês (hm³) |
|---|---:|---|---:|
| 117 · Guarapiranga | 124,074 | 14/01 às 09h | 122,47 |
| 190 · Boa Esperança | 725,934 | 31/01 às 13h | 14,48 |

Esses limites inferiores vêm do balanço acumulado das afluências e do armazenamento inicial. A distribuição horária das folgas na solução do otimizador pode ser diferente. Para reproduzir o contraste, altere apenas `HABILITA_EVAPORACAO` e compare os dois estudos. Para essas duas UHEs, confira a precisão de `PCV0…4` e `PAC0…4`, a área obtida no volume inicial e `EVAPM1` em `deck/sistema/cadastro_uhe.yaml`.
