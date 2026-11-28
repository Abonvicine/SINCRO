# Diagnóstico do despacho

O status `infeasible` indica que o solver comprovou inviabilidade. Limite de tempo, interrupção e falha numérica são registrados com o status próprio. O modo de validação cobre as primeiras `HORAS_VALIDACAO` horas a partir de `PER_INI`.

## Controles em config.json

Com `MODO_APENAS_FOLGAS: true`, o despacho começa com folgas nas restrições operativas que as permitem. Se o solver comprovar inviabilidade e `HABILITA_FOLGAS_BALANCOS` estiver habilitada, a próxima tentativa acrescenta folgas físicas ao mesmo objetivo econômico. O modo grava relatórios e violações inclusive no horizonte reduzido. Com `false`, executa primeiro a tentativa sem folgas.

| Chave | Efeito de `false` |
|---|---|
| `HABILITA_EVAPORACAO` | Zera a vazão evaporada e dispensa a construção da aproximação da área. |
| `HABILITA_PERDAS_HIDRAULICAS` | Usa a queda bruta na produção hidrelétrica. |
| `HABILITA_USOS_CONSULTIVOS` | Dispensa a planilha de usos e zera essa contribuição ao balanço. |
| `HABILITA_FOLGAS_BALANCOS` | Encerra o caso se ele continuar inviável após relaxar os limites declarados nas planilhas. |

Com `MODO_APENAS_FOLGAS: false`, o modelo tenta primeiro o despacho original. Se ele for inviável, tenta novamente com as folgas nas restrições declaradas. Cada família tem suas próprias folgas, inclusive quando uma restrição elétrica e uma hidráulica usam o mesmo código e vigência. Somente se a segunda tentativa também for inviável, o modelo abre o diagnóstico físico.

`METODO_LP` seleciona o algoritmo do HiGHS para os problemas lineares. Use `choose` para seleção pelo solver, `ipm` para pontos interiores ou `simplex` para simplex. Quando o recorte da área requer variáveis inteiras, o modelo usa o solucionador inteiro do HiGHS.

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
