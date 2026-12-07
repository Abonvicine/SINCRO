# Validação do template DESSEM de janeiro de 2026

O comando `sincro -converter dessem DS_CCEE_012026_SEMREDE_RV0D01 -o SINCRO-DESSEM` gerou 48 horas, de 1º de janeiro às 00h a 2 de janeiro às 23h. A grade TM produziu 6 horas de patamar 1, 19 de patamar 2 e 23 de patamar 3. O caso contém 168 UHE, 97 UTE e 3.443 entidades de geração não simulada. O template distribui 26 arquivos, incluindo o cadastro de grupos elétricos.

## Regras aplicadas

- **Histórico hidráulico.** O conversor usa as horas anteriores ao início necessárias para cada ligação TVIAG entre usinas. Na ligação 174 → 178 faltam as seis meias-horas das 21h às 24h de 31 de dezembro de 2025. O conversor emitiu alerta e omitiu essas três horas na planilha. O balanço do SINCRO usa zero para a defluência histórica ausente. A ligação 175 → 178 conservou seus próprios dados.
- **Contratos.** As 19 RE com termos FE foram omitidas integralmente. São as RE 815, 816, 823 a 826, 829 a 832, 841, 842, 912, 942, 946, 957, 960, 979 e 980. A mesma dependência atingiu as LPP 101, 102, 104, 106, 112 e 113. O template contém as LPP 103, 111 e 114, com 34 cortes ao todo.

## Decisões de modelagem em aberto

| Tema | Resultado observado | Decisão para o caso |
|---|---|---|
| Porto Primavera, UHE 46 | No despacho da primeira hora, a cota mínima de 257,30 m da OPERUH 99219 foi convertida em 16.324,833 hm³. A relaxação reduziu o limite em 69,967 hm³. O segundo PL atingiu o ótimo com esse limite ajustado. | Conferir a curva cota-volume, o balanço da primeira hora e as demais restrições antes de definir se a cota deve admitir folga. |
| Restrições hidráulicas | Das 319 OPERUH, 263 foram incluídas, 11 foram classificadas como dominadas e 45 foram excluídas. Entre as incluídas, há 237 limites, 24 variações e 2 médias. A configuração ativa os 237 limites. | Definir a ativação das variações e médias e rever as exclusões por regra operativa. |
| Seção de rio 1 | Os registros TVIAG de Itaipu (66, 24 h) e Baixo Iguaçu (83, 15 h) apontam para a seção 1. O modelo trata o trânsito entre UHE. | Definir a representação da seção e sua curva de propagação. |
| Produtividade e custo futuro | A conversão adota produtividade constante e 15 cortes de armazenamento. O custo futuro do teste de uma hora foi de R$ 1,198 trilhão, frente a R$ 990 mil de custo térmico. | Validar as unidades monetárias e a referência dos volumes dos cortes. Definir se o template deve usar FPHA. |

A aba **Mapeamento** de [restricoes_hidraulicas.xlsx](../deck/entradas/restricoes_hidraulicas.xlsx) documenta as decisões por código. Das 45 exclusões, 29 decorrem de condições específicas da operação, 9 de vigência parcial, 5 de tipo, janela ou histórico sem correspondência, 1 de fronteira de meia hora e 1 de variação de armazenamento ou média de cota.

O [log do despacho de uma hora](resultado_DESSEM_1h/inviab.log) registra o ajuste de Porto Primavera, déficit zero e o término ótimo. A validação das 48 horas cobre a conversão e a leitura dos dados. A otimização foi executada para a primeira hora.
