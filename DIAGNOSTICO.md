# Diagnóstico do despacho

O status `infeasible` indica que o solver comprovou inviabilidade. Limite de tempo, interrupção e falha numérica são registrados com o status próprio. O modo de validação cobre as primeiras `HORAS_VALIDACAO` horas a partir de `PER_INI`.

## Controles em config.json

Com `MODO_APENAS_FOLGAS: true`, o despacho começa com folgas nas restrições operativas que as permitem. Se o solver comprovar inviabilidade e `HABILITA_FOLGAS_BALANCOS` estiver habilitada, a próxima tentativa acrescenta folgas físicas ao mesmo objetivo econômico. O modo grava relatórios e violações inclusive no horizonte reduzido. Com `false`, executa primeiro a tentativa sem folgas.

| Chave | Efeito de `false` |
|---|---|
| `HABILITA_EVAPORACAO` | Zera a vazão evaporada e dispensa a construção da aproximação da área. |
| `HABILITA_ENGOLIMENTO_MAXIMO` | Usa a vazão efetiva de cadastro como limite fixo por máquina. |
| `HABILITA_POLI_JUSANTE` | Usa `CFUGAMED` como cota do canal de fuga e dispensa a leitura das curvas. |
| `HABILITA_AFOGAMENTO_EXPLICITO` | Desliga apenas o piso de afogamento e conserva a interpolação das curvas de jusante. |
| `HABILITA_PERDAS_HIDRAULICAS` | Usa a queda bruta na produção hidrelétrica. |
| `HABILITA_USOS_CONSULTIVOS` | Dispensa a planilha de usos e zera essa contribuição ao balanço. |
| `HABILITA_FOLGAS_BALANCOS` | Encerra o caso se ele continuar inviável após relaxar os limites declarados nas planilhas. |

Com `MODO_APENAS_FOLGAS: false`, o modelo tenta primeiro o despacho original. Se ele for inviável, tenta novamente com as folgas nas restrições declaradas. Cada família tem suas próprias folgas, inclusive quando uma restrição elétrica e uma hidráulica usam o mesmo código e vigência. Somente se a segunda tentativa também for inviável, o modelo abre o diagnóstico físico.

`METODO_LP` seleciona o algoritmo do HiGHS para os problemas lineares. Use `choose` para seleção pelo solver, `ipm` para pontos interiores ou `simplex` para simplex. Quando o recorte da área requer variáveis inteiras, o modelo usa o solucionador inteiro do HiGHS.

## Engolimento máximo por hora

Ative `HABILITA_ENGOLIMENTO_MAXIMO` para aplicar o cálculo da seção 9.16 do Manual DESSEM 22. O primeiro despacho usa o volume inicial. Os seguintes usam a média dos volumes de início e fim de cada hora. A queda considera o polinômio cota–volume, a cota do canal de fuga e as perdas hidráulicas habilitadas. O cálculo usa as quantidades de máquinas do cadastro vigente durante todo o horizonte.

Para cada grupo ativo, o limite hidráulico de uma máquina é `QEF × (queda líquida / HEF média)^FATOR_ENG`, com a HEF ponderada pelo número de máquinas da usina. O limite do gerador é `POTEF / (PROD_ESP × queda líquida)`. Aplica-se o menor dos dois e zera-se o limite em queda não positiva. Essa conversão de potência usa a queda da iteração, inclusive quando o despacho usa produção constante.

Compare `qtur` com `qmax_eng` em `hidro.xlsx`. Ambos estão em m³/s e o segundo soma os limites efetivamente aplicados às máquinas. Em `highs.log`, cada despacho ótimo registra a maior variação entre limite aplicado e recalculado, somando as diferenças absolutas das máquinas de cada UHE/hora. A tolerância é 0,1 m³/s. Com as curvas de jusante, o próximo despacho aplica metade da correção e admite até 100 iterações. Com cota fixa, aplica a correção completa em até 20. Atingir o limite sem convergir encerra a execução com erro.

## Polinômios de jusante

`HABILITA_POLI_JUSANTE` aciona a leitura de `sistema/poli_jusante.yaml` independentemente da flag de engolimento. O YAML preserva os índices das famílias do deck, a cota de referência em metros e os trechos em ordem de vazão. A consulta usa a vazão turbinada e acrescenta o vertimento nas UHEs com `VERT_CFUGA`. As contribuições laterais externas do arquivo DESSEM `vazaolateral.csv` ficam fora deste cálculo.

A avaliação segue as seções 9.15.3–9.15.5 do manual. Cada família fornece a cota pelo polinômio do trecho correspondente à vazão. O nível do reservatório imediatamente a jusante determina a interpolação linear entre famílias. Fora das faixas cadastradas, o SIRIUS usa o valor na extremidade mais próxima. Se o reservatório a jusante estiver fora da simulação, usa a família de menor cota de referência. O afogamento explícito limita inferiormente o resultado ao nível de montante da UHE de jusante quando esse nível está disponível. UHEs sem curvas usam `CFUGAMED`.

Com `PROD_HIDR=CONSTANTE`, a produtividade usa a cota de referência durante todo o despacho. Essa cota é calculada com os volumes iniciais e a defluência da hora anterior, assumida zero quando ausente. Onde o vertimento não influencia o canal, a vazão turbinada inicial é estimada limitando a defluência histórica à vazão nominal. No engolimento, a cota é reavaliada com a descarga efetivamente despachada e o volume médio horário a jusante. Em `LINEARIZADA`, a expressão de geração usa a descarga e o volume de fim da hora como variáveis de decisão e requer um solver que aceite expressões não lineares.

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

A função objetivo inclui o custo de operação, as penalidades individuais das restrições e o custo das folgas físicas abertas. Em `sistema/penalidades.yaml`, `FATOR_FOLGA_FISICA` multiplica o maior custo unitário entre déficit e folgas operativas habilitadas, com referência mínima de R$ 1. Cada m³/s por hora ou MWh artificial conta uma unidade; uma violação de 0,0036 hm³ na meta final também conta uma unidade. Os limites de armazenamento permanecem rígidos. Na evaporação, a folga reduz a magnitude da vazão calculada até zero, respeitando seu sinal e a habilitação por UHE. A vazão efetiva aparece em `qevap` e o ajuste em `folga_evaporacao`. O CMO reflete o despacho com as penalidades aplicadas.

Em `inviab.log`, a tentativa `diagnostico_balancos` identifica a solução com esse relaxamento. Os eventos `violacao` informam o código da usina ou submercado, a hora, o sentido e a unidade. Água ou energia adicionada artificialmente precisa ser explicada antes de usar o despacho como programação de operação. Os relatórios `hidro.xlsx` e `balanco_submercado.xlsx` incluem colunas de folga quando esse diagnóstico é acionado.

## Janeiro de 2026

Quando o despacho original é inviável, o evento `falta_minima_cabeceira` em `inviab.log` registra a primeira hora e um limite inferior de falta acumulada nas usinas sem entradas de montante, desvio ou bombeamento. Esse cálculo usa as afluências, os usos e o menor valor de evaporação possível no mês dentro dos limites de volume. Ele pode identificar falta de água antes do término da otimização com folgas. Outros tipos de inviabilidade exigem a análise das restrições.

Com as entradas examinadas, duas usinas sem aportes de montante, desvio ou bombeamento já demonstram a inviabilidade física. A tabela usa um cálculo favorável ao armazenamento: descarga zero e, a cada hora, a **menor** evaporação possível na faixa de volume operacional. Mesmo nesse cenário o volume mínimo é atingido e falta água.

| UHE | Menor evaporação (m³/s) | Primeira hora abaixo do mínimo | Limite inferior da água faltante no mês (hm³) |
|---|---:|---|---:|
| 117 · Guarapiranga | 124,074 | 14/01 às 09h | 122,47 |
| 190 · Boa Esperança | 725,934 | 31/01 às 13h | 14,48 |

Esses limites inferiores vêm do balanço acumulado das afluências e do armazenamento inicial. A distribuição horária das folgas na solução do otimizador pode ser diferente. Para reproduzir o contraste, altere apenas `HABILITA_EVAPORACAO` e compare os dois estudos. Para essas duas UHEs, confira a precisão de `PCV0…4` e `PAC0…4`, a área obtida no volume inicial e `EVAPM1` em `cadastro_uhe.xlsx`.
