# Diagnóstico do despacho

O status `infeasible` indica que o solver comprovou inviabilidade. Limite de tempo, interrupção e falha numérica são registrados com o status próprio. O modo de validação cobre as primeiras `HORAS_VALIDACAO` horas a partir de `PER_INI`.

## Controles em config.json

Com `HABILITA_PL_INICIAL: true`, o despacho começa pelo PL físico, sem folgas, preservando a função objetivo e os domínios das variáveis. Permanecem ativas as famílias físicas cadastradas em `core/diagnostico.py`: balanços hídrico e energético, evaporação, limites físicos de volume, engolimento e FPHA. A meta operativa de armazenamento final, quando habilitada, entra no despacho com folgas. Os máximos de geração térmica, oferta renovável e bombeamento também são preservados. Os mínimos operativos dessas três famílias voltam no despacho com folgas. A etapa ajusta o engolimento até a tolerância hidráulica e aparece como `pl_inicial_fisico` nos registros. Em caso de sucesso, o despacho com folgas parte do último ótimo e resolve uma vez por tentativa com os limites vigentes. A partida física fica fora da contagem das tentativas de convergência.

Com `AJUSTAR_ENGOLIMENTO_APENAS_NO_PL_INICIAL: true`, o recálculo hidráulico termina no PL físico inicial. As tentativas de convergência seguintes usam os limites vigentes e aplicam a política habitual de folgas e penalidades. Se a partida física falhar, o log avisa que esses limites ficaram sem confirmação de convergência. Com a flag em `false` ou ausente, o despacho final reavalia o engolimento, e o despacho com folgas também o ajusta se a partida física falhar ou estiver desabilitada.

Com `METODO_LP: "hipo"` e `HABILITA_CROSSOVER: true`, o despacho solicita pontos interiores e crossover em todos os PLs, inclusive nas reotimizações de engolimento e nas novas tentativas de convergência. Entre PLs, o programa envia os últimos valores primais ótimos ao HiGHS e descarta a base anterior para permitir uma nova resolução por pontos interiores. O solver controla a inicialização interna da barreira. O arquivo `highs.log` registra o método executado e o resultado do crossover. Se a base obtida pelo crossover for imprecisa, o próprio HiGHS pode realizar iterações de refinamento com simplex no mesmo PL. Quando o HiPO informa que omitiu o crossover e o solver declara ótimo, o programa repete o PL com HiPO, crossover ativado e presolve desligado. Uma segunda omissão gera o término `crossover_nao_executado`.

`GAP_CONVERGENCIA` configura a tolerância de otimalidade do PL em cada etapa do despacho. Use uma fração, por exemplo `0.001` para 0,1%. O valor alimenta as opções `optimality_tolerance` e `ipm_optimality_tolerance` do HiGHS. O engolimento tem um critério próprio em m³/s.

O despacho começa com todas as restrições ativas dotadas de folgas contínuas penalizadas. O primeiro ótimo determina o ajuste de cada linha e hora. O ajuste é medido na expressão original da restrição. Na primeira tentativa de convergência, desvios de até 1e-7 na unidade da linha são tratados como ruído numérico. Em uma nova tentativa de convergência, qualquer desvio remanescente pode ser transferido. Em uma desigualdade, amplia-se apenas o lado violado. Em uma igualdade, desloca-se o lado direito pelo desvio líquido, preservando a igualdade. Em seguida, o programa remove as variáveis de folga e resolve novamente. Os ajustes valem somente para a execução em curso.

`MAX_CICLOS_RELAXACAO` é um inteiro positivo e inclui a primeira tentativa de convergência. O padrão é 3. Se o solver terminar sem comprovar o ótimo ou o engolimento não convergir, a próxima tentativa parte dos ajustes e dos coeficientes de engolimento já obtidos. Após um ótimo, cada PL seguinte recebe do Pyomo os valores primais da última solução ótima, inclusive entre etapas e tentativas de convergência. As folgas recém-abertas começam em zero. Um PL inviável conserva a última partida disponível. O primeiro ótimo sem folgas encerra a execução e gera os relatórios, inclusive no modo de validação. Ao esgotar as tentativas de convergência, o programa publica os relatórios do último despacho ótimo com folgas, com os duais e as penalidades daquela solução. O resumo identifica a etapa e a tentativa de origem. Se nenhum despacho com folgas atingiu o ótimo, o programa registra a falha.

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

Ative `HABILITA_ENGOLIMENTO_MAXIMO` para aplicar o cálculo da seção 9.16 do Manual DESSEM 22. O primeiro despacho usa o volume inicial. Os seguintes usam a média dos volumes de início e fim de cada hora. A queda considera o polinômio cota–volume, a cota do canal de fuga e as perdas hidráulicas habilitadas. O cálculo usa as quantidades de máquinas do cadastro vigente durante todo o horizonte.

Para cada grupo ativo, o limite hidráulico de uma máquina é `QEF × (queda líquida / HEF média)^FATOR_ENG`, com a HEF ponderada pelo número de máquinas da usina. O limite do gerador é `POTEF / (PROD_ESP × queda líquida)`. Aplica-se o menor dos dois e zera-se o limite em queda não positiva. Essa conversão de potência usa a queda da iteração, inclusive quando o despacho usa produção constante.

Compare `qtur` com `qmax_eng` em `hidro.xlsx`. Ambos estão em m³/s e o segundo soma os limites efetivamente aplicados às máquinas. Em `highs.log`, cada despacho ótimo registra a maior variação entre limite aplicado e recalculado, somando as diferenças absolutas das máquinas de cada UHE/hora. A tolerância é 0,1 m³/s. A cada PL todas as UHEs e horas são verificadas. Somente os pares UHE/hora acima da tolerância recebem novos limites para o PL seguinte. Com as curvas de jusante, o próximo despacho aplica metade da correção e admite até 100 iterações. Com cota fixa, aplica a correção completa em até 20. Atingir o limite sem convergir aciona a próxima tentativa de convergência disponível.

## Polinômios de jusante

`HABILITA_POLI_JUSANTE` aciona a leitura de `sistema/poli_jusante.yaml` independentemente da flag de engolimento. O YAML preserva os índices das famílias do deck, a cota de referência em metros e os trechos em ordem de vazão. A consulta usa a vazão turbinada e acrescenta o vertimento nas UHEs com `VERT_CFUGA`. As contribuições laterais externas do arquivo DESSEM `vazaolateral.csv` ficam fora deste cálculo.

A avaliação segue as seções 9.15.3–9.15.5 do manual. Cada família fornece a cota pelo polinômio do trecho correspondente à vazão. O nível do reservatório imediatamente a jusante determina a interpolação linear entre famílias. Fora das faixas cadastradas, o SIRIUS usa o valor na extremidade mais próxima. Se o reservatório a jusante estiver fora da simulação, usa a família de menor cota de referência. O afogamento explícito limita inferiormente o resultado ao nível de montante da UHE de jusante quando esse nível está disponível. UHEs sem curvas usam `CFUGAMED`.

Com `PROD_HIDR=CONSTANTE`, a produtividade usa a cota de referência durante todo o despacho. Essa cota é calculada com os volumes iniciais e a defluência da hora anterior, assumida zero quando ausente. Onde o vertimento não influencia o canal, a vazão turbinada inicial é estimada limitando a defluência histórica à vazão nominal. No engolimento, a cota é reavaliada com a descarga efetivamente despachada e o volume médio horário a jusante. Em `FPHA`, hiperplanos limitam a geração. O despacho aceita apenas `CONSTANTE` e `FPHA`, e as expressões das restrições hidráulicas e elétricas devem ser lineares nas variáveis de decisão.

Em `hidro.xlsx`, `curva_jusante` indica se a UHE tem curva no YAML. Compare `hjus_referencia_m` com `hjus_operativa_m` (calculada com volume médio a jusante e `q_canal_m3s`) para identificar o efeito do despacho na cota.

### Afogamento explícito

Com as curvas habilitadas, `HABILITA_AFOGAMENTO_EXPLICITO` aplica a seção 9.15.5 às usinas marcadas com `sim` no registro `HIDRELETRICA-CURVAJUSANTE-AFOGAMENTO-EXPLICITO-USINA` de `polinjus.csv`. A cota efetiva é o maior valor entre a cota interpolada e o nível de montante do reservatório imediatamente a jusante. A diferença reduz a queda bruta usada no cálculo. No modo de produção constante, o ajuste da produtividade ocorre na condição inicial. O engolimento habilitado usa o ajuste horário.

Em `hidro.xlsx`, filtre `afogamento_habilitado` e examine `correcao_afogamento_m`. Um valor positivo informa, em metros, quanto o piso elevou a cota do canal. Zero indica que a curva já estava no nível de jusante ou acima dele. Uma célula vazia indica tratamento desligado para aquela UHE ou ausência de nível do reservatório a jusante. As colunas `hjus_sem_afogamento_m` e `nivel_reservatorio_jusante_m` permitem reproduzir a comparação. Para comparar dois despachos, altere apenas `HABILITA_AFOGAMENTO_EXPLICITO`.

## Função de produção aproximada por hiperplanos

`PROD_HIDR = "FPHA"` ativa a aproximação das seções 9.15.10–9.15.12 do Manual DESSEM 22. A geração total da UHE, em MW, fica abaixo de cada plano `g0 + gV × Vmedio + gQ × Qtur + gL × Qlateral`. O balanço elétrico recebe a geração dos grupos nos respectivos submercados. Cada grupo respeita a potência instalada e um limite de produtividade por vazão própria. Uma UHE sem máquinas gera zero.

Os cortes ficam em `sistema/cortes_fpha.json`. Com `REUTILIZAR_CORTES_FPHA = true`, o modelo compara a assinatura dos parâmetros numéricos que definem a grade e a FPH e confere a integridade dos coeficientes. Se o arquivo faltar, estiver ilegível ou a assinatura diferir, recalcula o conjunto e substitui o arquivo após concluir a gravação. Com `false`, recalcula na montagem do modelo. Os demais modos de produção dispensam a leitura dos dados e cortes da FPHA.

**Construção da superfície.** São amostrados a cota de montante, o canal de fuga, as perdas habilitadas e a produtividade específica de cadastro. A construção fixa o remanso e o afogamento no nível inicial do reservatório a jusante. A grade em `sistema/dados_fpha.yaml` usa cinco pontos de vazão por UHE. Usinas com volume útil positivo usam cinco pontos de volume, incluindo os dois extremos físicos. Na regularização diária os pontos são equidistantes. Na semanal ou mensal, os três interiores ficam na janela de 2% do volume útil em torno do inicial, ajustada aos limites físicos. Usinas a fio d’água (VOLMAX igual a VOLMIN) usam apenas o volume fixo. A grade de turbinamento vai de zero à vazão nominal ou, com engolimento habilitado, ao teto obtido pelas capacidades de turbina e gerador. O SIRIUS calcula as faces superiores da envoltória e ajusta seu fator multiplicativo por mínimos quadrados em 30 pontos da janela.

**Vazão lateral.** As MLTs mensais por posto estão em `sistema/mlt.yaml`, extraídas de `mlt.dat`. Os fatores de `vazaolateral.csv` estão em `sistema/dados_fpha.yaml`. O cálculo usa o vertimento conforme o cadastro e aplica os fatores específicos de Itaipu, Belo Monte e Fontes AB/C. As influências externas usam as defluências e incrementais da mesma hora do estudo. Para Belo Monte, a contribuição incremental 314 usa a série da UHE 314 (Pimental). A faixa de ajuste lateral vai até duas vezes a MLT do posto, usando o maior mês do horizonte, ou até a vazão nominal para posto sem MLT positiva. A secante utiliza o trecho decrescente da produção. A extensão linear das faces admite geração zero durante cheias em todo o domínio de vazões do PL. Essa extensão pode superestimar a geração sob vertimento alto.

**Engolimento e conferência.** Quando os cortes e as curvas de jusante estão ativos, o despacho atualiza separadamente as aproximações locais dos limites de turbina e gerador em função da vazão de canal e do volume médio. Após cada solução, compara o limite aplicado ao limite hidráulico exato e mantém a tolerância de 0,1 m³/s por UHE/hora. Em `hidro.xlsx`, `fpha_envoltoria_mw` é o menor dos cortes no ponto despachado e `fph_exata_mw` reavalia a hidráulica com os volumes e vazões da solução. `desvio_envoltoria_mw` mede o erro da aproximação. `desvio_geracao_fpha_mw` inclui também o efeito de operar abaixo dos cortes e dos limites de potência. Valores positivos indicam superestimativa em relação à FPH exata.

## Como interpretar o diagnóstico físico

As restrições RH e RE usam seu `CUSTO_FOLGA`. Para limites operativos sem custo individual, o valor vem de `FOLGA_OPERATIVA` em `sistema/penalidades.yaml`. A penalidade física multiplica o maior custo entre déficit, folga operativa padrão e custos individuais ativos (com piso de R$ 1) por `FATOR_FOLGA_FISICA`. Ela se aplica aos balanços, à evaporação, aos limites de volume e meta final, ao engolimento e a todas as linhas da FPHA, incluindo potência instalada. Desvios de armazenamento em hm³ são divididos por 0,0036 para obter o equivalente em m³/s durante uma hora. Para os cortes de custo futuro, a penalidade é o desvio em reais multiplicado pelo fator, revertendo a escala numérica de cada corte. Os domínios das variáveis, os limites numéricos de cadastro do modelo e a ausência de equipamentos ou fontes desabilitadas continuam definindo o espaço de decisão.

Em `inviab.log`, os eventos `tentativa` identificam a tentativa de convergência, a etapa e o término. Cada `violacao` informa a linha do PL, o lado, os limites antes e depois do ajuste e seu custo. Os valores usam a orientação e a escala da linha no Pyomo. O evento `penalidades_relaxacao` separa os custos físicos e operativos do primeiro despacho de cada tentativa de convergência. As parcelas finais da função objetivo e os CMOs correspondem ao despacho com os limites ajustados e sem custos de folga. Nos relatórios, as colunas de água e energia adicionada ou retirada representam os ajustes fixos acumulados dos balanços. Em `hidro.xlsx`, compare `qevap` com `qevap_calculada` para identificar o ajuste de evaporação.

## Janeiro de 2026

O evento `falta_minima_cabeceira` estima a falta mínima de água nas cabeceiras com os dados originais, antes de qualquer ajuste.

Com as entradas examinadas, duas usinas sem aportes de montante, desvio ou bombeamento já demonstram a inviabilidade física. A tabela usa um cálculo favorável ao armazenamento: descarga zero e, a cada hora, a **menor** evaporação possível na faixa de volume operacional. Mesmo nesse cenário o volume mínimo é atingido e falta água.

| UHE | Menor evaporação (m³/s) | Primeira hora abaixo do mínimo | Limite inferior da água faltante no mês (hm³) |
|---|---:|---|---:|
| 117 · Guarapiranga | 124,074 | 14/01 às 09h | 122,47 |
| 190 · Boa Esperança | 725,934 | 31/01 às 13h | 14,48 |

Esses limites inferiores vêm do balanço acumulado das afluências e do armazenamento inicial. A distribuição horária das folgas na solução do otimizador pode ser diferente. Para reproduzir o contraste, altere apenas `HABILITA_EVAPORACAO` e compare os dois estudos. Para essas duas UHEs, confira a precisão de `PCV0…4` e `PAC0…4`, a área obtida no volume inicial e `EVAPM1` em `cadastro_uhe.xlsx`.
