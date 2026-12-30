<p align="center">
  <img src="https://raw.githubusercontent.com/Abonvicine/SINCRO/main/assets/sincro-banner.png" alt="SINCRO — Simulador Individualizado e Cronológico da Operação" width="100%">
</p>

<h1 align="center">SINCRO</h1>
<p align="center"><strong>Simulador Individualizado e Cronológico da Operação</strong></p>
<p align="center">
  <img src="https://img.shields.io/badge/status-Alpha-D90050" alt="Status: Alpha">
  <a href="https://pypi.org/project/sincro/"><img src="https://img.shields.io/pypi/v/sincro?color=06234D" alt="Versão no PyPI"></a>
  <a href="https://github.com/Abonvicine/SINCRO/blob/main/LICENSE"><img src="https://img.shields.io/badge/licen%C3%A7a-Apache%202.0-06234D" alt="Licença Apache 2.0"></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-06234D" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/otimiza%C3%A7%C3%A3o-Pyomo%20%7C%20HiGHS-00A9F4" alt="Pyomo e HiGHS">
  <img src="https://img.shields.io/badge/resolu%C3%A7%C3%A3o-hor%C3%A1ria-06234D" alt="Resolução horária">
  <a href="https://doi.org/10.5281/zenodo.25074326"><img src="https://zenodo.org/badge/DOI/10.5281/zenodo.25074326.svg" alt="DOI"></a>
</p>

<p align="center">
  <a href="#sobre">Sobre</a> ·
  <a href="#funcionalidades">Funcionalidades</a> ·
  <a href="#como-executar">Como executar</a> ·
  <a href="#conversão-de-decks">Conversores</a> ·
  <a href="#resultados">Resultados</a> ·
  <a href="#validação-e-desempenho">Validação</a> ·
  <a href="#como-citar">Citação</a>
</p>

## Sobre

O **SINCRO** é um modelo computacional de otimização destinado à simulação individualizada e cronológica da operação do Sistema Interligado Nacional (SIN). Sua formulação representa o despacho hidrotérmico em resolução horária, considerando as características operativas dos recursos energéticos e as interdependências espaciais e temporais do sistema.

Desenvolvido em Python, com [Pyomo](https://www.pyomo.org/) e o solver de código aberto [HiGHS](https://highs.dev/), permite realizar estudos retrospectivos e prospectivos, avaliar cenários operativos e investigar a formação do custo marginal de operação (CMO) sob diferentes condições físicas, econômicas e hidrológicas.

O projeto é desenvolvido no contexto de pesquisa de mestrado na Universidade Estadual de Campinas (UNICAMP). A versão **0.2.0 — Alpha** consolida a evolução da formulação matemática, dos conversores de dados e das ferramentas de diagnóstico e análise. O software encontra-se em fase de pré-produção e validação.

O SINCRO é uma ferramenta de pesquisa independente. Não é um modelo oficial de formação do PLD nem substitui os modelos empregados nos processos oficiais do setor elétrico brasileiro.

## Funcionalidades

| Componente | Representação |
| :--- | :--- |
| Hidrelétricas | Reservatórios individualizados, balanços hídricos, cascatas, tempos de viagem, evaporação, usos consultivos, desvios, bombeamentos e controle de cheias. |
| Produção hidráulica | Produtibilidade constante ou função de produção hidráulica aproximada por hiperplanos (FPHA), com perdas, canal de fuga, afogamento e engolimento máximo. |
| Termelétricas | Despacho individualizado, custos variáveis unitários, disponibilidades e inflexibilidades. |
| UNSI | Usinas não simuladas individualmente, com cadastro por código, oferta horária e possibilidade de corte configurável. |
| Armazenamento | Sistemas de armazenamento de energia (SAE), com limites de potência, energia e rendimento. |
| Rede elétrica | Balanços de potência por submercado, intercâmbios, grupos de geração e restrições elétricas lineares por partes (LPP). |
| Contratos | Importações e exportações (CI/CE), preços, limites de despacho e rampas. |
| Política operativa | Metas de armazenamento ou função de custo futuro (FCF), com cortes importados do DECOMP e tratamentos de acoplamento. |
| Interoperabilidade | Conversão de decks DECOMP, DESSEM e composição híbrida de fontes. |
| Diagnóstico | Validação estática, identificação de inviabilidades, relaxações rastreáveis e checkout do despacho final. |
| Interface | CLI, editor local de decks e painel de resultados. |

### Novidades da versão 0.2.1

- Correção da interpretação das vigências dos registros PQ do DECOMP, preservando as declarações aplicáveis aos estágios subsequentes.
- Aprimoramento da referência temporal do conversor DESSEM, incluindo transições entre meses e anos.
- Tratamento de declarações operativas com início anterior ao horizonte de simulação.
- Recorte automático das vigências ao período de estudo.
- Ampliação da representação das restrições hidráulicas do OPERUH, incluindo restrições com vigência parcial.
- Remoção dos filtros estruturais que limitavam a conversão de restrições hidráulicas temporárias.
- Validação dos conversores com decks DECOMP e DESSEM e aprovação da bateria de 123 testes automatizados.

A versão 0.2.1 é uma atualização corretiva, preservando a formulação matemática e a estratégia de solução por programação linear da versão 0.2.0.

### Novidades da versão 0.2.0

- Reformulação das disponibilidades das UNSI por limites de variáveis, com geração fixa quando o corte não é permitido.
- Limites físicos rígidos para capacidades máximas de geração térmica, bombeamento e potência dos grupos de máquinas hidráulicas.
- Eliminação de folgas redundantes e compartilhamento de folgas entre hiperplanos da FPHA e limites de engolimento.
- Redução exata de hiperplanos redundantes da FPHA e redução aproximada opcional, controlada por tolerância percentual.
- Hierarquia de penalidades compatível com a natureza física e operativa das restrições.
- Configuração independente do crossover por PL e tratamento do escalonamento numérico pelo HiGHS.
- Conversores DECOMP, DESSEM e híbrido, restrições LPP, contratos CI/CE, controle de cheias e grupos elétricos.
- Editor de entradas, validação estática e conferência das restrições originais do despacho.

### Estratégia de solução

O núcleo do modelo utiliza programação linear (PL). A função objetivo considera os custos imediatos de operação, o custo futuro quando habilitado e as penalidades associadas à operação.

No modo direto, com o último PL sem folgas, a resolução é composta por duas etapas:

1. **PL com folgas penalizadas:** identifica violações nas restrições relaxáveis, preservando os limites rígidos da formulação.
2. **PL com restrições ajustadas:** resolve o despacho com os limites reconstruídos e sem as variáveis artificiais de folga do primeiro PL, permitindo a análise dos resultados e dos multiplicadores duais.

A otimalidade do segundo PL refere-se ao problema ajustado. O checkout verifica separadamente as restrições originais e os limites das variáveis, segundo a tolerância configurada.

### Tratamento numérico e FPHA

O SINCRO mantém as unidades físicas das variáveis e restrições, com função objetivo expressa em milhares de reais. O presolve, o escalonamento numérico e a recuperação das soluções primal e dual são realizados internamente pelo HiGHS.

A redução da FPHA pode eliminar hiperplanos cuja redundância seja certificada matematicamente. A redução aproximada permite remover hiperplanos adicionais mediante um limite de erro por usina, expresso como percentual da potência instalada, no domínio utilizado pelo procedimento. Essa opção pode alterar a aproximação da função de produção e deve ser considerada na comparação entre estudos.

## Como executar

### Pré-requisitos

- Python 3.10 ou superior (ambiente de referência: Windows).
- Dados cadastrais e séries de entrada compatíveis com o horizonte escolhido.
- As dependências Python são instaladas pelo `pip`, incluindo Pyomo, HiGHS, NumPy, pandas, PyYAML, openpyxl, typing_extensions, idecomp e idessem.
- A versão de referência do HiGHS para esta release é 1.16.0.

### Instalação pelo PyPI

```bash
python -m pip install sincro
```

Para instalar especificamente a versão 0.2.0, após sua publicação:

```bash
python -m pip install sincro==0.2.0
```

Recomenda-se um ambiente virtual dedicado. No Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install sincro
sincro --help
```

Caso a ativação esteja bloqueada pela política do PowerShell, chame diretamente `.\.venv\Scripts\python.exe` e `.\.venv\Scripts\sincro.exe`.

### Primeiro estudo

Em um diretório de trabalho sem um deck existente:

```powershell
sincro -template
Expand-Archive -Path deck_modelo.zip -DestinationPath .
sincro -validar ./deck
sincro -run ./deck
sincro -checkout ./deck
sincro -view ./deck/saidas
```

O deck modelo contém os arquivos necessários ao estudo de exemplo, com 168 estágios horários, de 28/11/2026 a 04/12/2026. O comando de template preserva um ZIP de mesmo nome que já exista no destino. A instalação pelo PyPI não exige acesso ao repositório de desenvolvimento.

### Comandos disponíveis

| Comando | Finalidade |
| :--- | :--- |
| `sincro -template` | Gerar o deck modelo em ZIP. |
| `sincro -deck ./deck` | Visualizar e editar entradas em interface local. |
| `sincro -validar ./deck` | Verificar estaticamente os dados e a formulação. |
| `sincro -run ./deck` | Executar o despacho. |
| `sincro -checkout ./deck` | Conferir os limites originais após a execução. |
| `sincro -view ./deck/saidas` | Abrir o painel de resultados. |
| `sincro -converter --help` | Consultar os conversores disponíveis. |

Os comandos aceitam caminhos absolutos e relativos. Use aspas quando o caminho contiver espaços. As interfaces locais aceitam `--porta` e `--sem-navegador`; use Ctrl+C para encerrar o servidor.

### Instalação para desenvolvimento

```powershell
git clone https://github.com/Abonvicine/SINCRO.git
cd SINCRO
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
python -m unittest discover -s tests -v
```

No Prompt de Comando do Windows, a ativação é feita com `.venv\Scripts\activate.bat`.

## Configuração e dados de entrada

Copie a pasta `deck/` para criar um novo estudo. Configure o horizonte, a modelagem e o solver em `config.json`. Coloque as séries temporais em `entradas/` e os cadastros em `sistema/`.

O exemplo abaixo apresenta um **trecho** da configuração do deck padrão desta versão. Preserve os demais campos do arquivo.

```json
{
  "NOME_ESTUDO": "SINCRO_DECK_TEMPLATE",
  "PER_INI": "28/11/2026 00:00",
  "PER_FIM": "04/12/2026 23:00",
  "MODO_VALIDACAO": false,
  "SEQUENCIA_EXECUCAO": "DIRETO",
  "SOLVER": "appsi_highs",
  "METODO_LP": "ipx",
  "NUMERO_THREADS": 6,
  "HABILITA_CROSSOVER": [false, true],
  "PRECISAO_NUMERICA": 1e-8,
  "GAP_CONVERGENCIA": 1e-9,
  "TOL_VIABILIDADE_PRIMAL": 1e-6,
  "TOL_VIABILIDADE_DUAL": 1e-6,
  "TOL_RELAXACAO": 1e-6,
  "ESTRATEGIA_FOLGAS": "COMPLETA",
  "HABILITA_FOLGAS_ULTIMO_PL": false,
  "PROD_HIDR": "FPHA",
  "LIMITE_HORAS_REGULARIZACAO": 0.0,
  "HABILITA_REDUCAO_FPHA": true,
  "TOL_REDUCAO_FPHA_PCT": 0.1
}
```

| Parâmetro | Significado |
| :--- | :--- |
| `METODO_LP` | Método de solução do PL (por exemplo, `ipx` ou `hipo`). |
| `HABILITA_CROSSOVER` | Valor booleano ou lista de booleanos correspondente às etapas da sequência de execução. |
| `GAP_CONVERGENCIA` | Tolerância de convergência do solver. |
| `TOL_VIABILIDADE_PRIMAL` / `TOL_VIABILIDADE_DUAL` | Tolerâncias de viabilidade primal e dual. |
| `TOL_RELAXACAO` | Tolerância utilizada na identificação de violações e no checkout. |
| `LIMITE_HORAS_REGULARIZACAO` | Limite inclusivo em horas para fixar o volume. O padrão é 0,0. |
| `HABILITA_REDUCAO_FPHA` | Habilita o procedimento de redução de hiperplanos. |
| `TOL_REDUCAO_FPHA_PCT` | Tolerância percentual da redução aproximada. Zero mantém apenas a redução exata. |

O crossover permite recuperar uma solução básica, mas pode exigir trabalho adicional do solver. Os métodos e as tolerâncias devem ser avaliados conforme o caso; a configuração do deck modelo não representa uma garantia de melhor desempenho para todos os estudos.

### Horas de regularização e usinas a fio d’água

O SINCRO calcula as horas de regularização por `(VOLMAX - VOLMIN) / (0.0036 × Σ MAQᵢ QEFᵢ)`, com volumes em hm³ e vazões nominais por máquina em m³/s. Usa o maior resultado entre as vigências do cadastro. UHEs com volume útil positivo e sem engolimento nominal conservam o armazenamento variável.

O padrão elimina apenas estados de volume útil nulo. Para incluir usinas com até seis horas, use `"LIMITE_HORAS_REGULARIZACAO": 6.0` em `config.json`. O valor deve ser finito e não negativo. Confira o `VUTIL` de entrada antes de ativar a aproximação. O volume permanece no valor inicial em todas as horas. Turbinamento e vertimento continuam variáveis e o balanço horário mantém os tempos de viagem, transferências, usos e evaporação. A aproximação pode alterar o despacho e o CMO.

O estado é preservado se houver restrição hidráulica ativa sobre `VARM`, volume de espera ou se o volume inicial não atender aos limites de alguma vigência ou à meta final habilitada. O volume fixo entra como constante nos cálculos da FPHA e da FCF. O relatório `valor_agua.xlsx`, aba `Terminal`, mostra `horas_regularizacao` e `volume_fixo`. A contagem exibida na execução é anterior ao presolve do solver.

### Folgas adaptativas

Em `config.json`, use `"ESTRATEGIA_FOLGAS": "ADAPTATIVA"` para reduzir as colunas auxiliares. O valor padrão `COMPLETA` mantém a estratégia anterior. A alternativa adaptativa prioriza a viabilidade física e pode mudar os ajustes, o custo e o CMO.

| Nível | Flexibilizações disponíveis |
| --- | --- |
| 1 | Restrições operativas, inclusive metas e volume de espera. Os balanços, as capacidades físicas e os mínimos térmicos e de bombeamento permanecem rígidos. |
| 2 | Acrescenta mínimos térmicos e de bombeamento, falta de água e excesso de energia nos submercados reais. Nós fictícios admitem os dois sentidos no balanço elétrico. |
| 3 | Recupera a flexibilização das capacidades físicas e dos dois sentidos do balanço hídrico. Os limites originais das variáveis permanecem válidos. |

O modelo transfere limites simples para as variáveis quando isso preserva a formulação. Mantém linhas para as secantes de engolimento e os limites recalculados entre etapas. Se um mínimo já superar a capacidade, a tentativa `2_local` libera apenas os mínimos incompatíveis, preservando as demais regras do nível 1. A validação estática continua apontando inconsistências dos dados originais.

Apenas um retorno `infeasible` na etapa penalizada aciona o próximo nível. No modo sequencial, o nível alcançado é mantido nas etapas seguintes. A lista de crossover continua indexada pelas etapas originais. As novas tentativas reutilizam a opção da etapa. O PL econômico final permanece sem folgas, exceto quando `HABILITA_FOLGAS_ULTIMO_PL` dispensa esse PL. Consulte os eventos `tentativa_folgas` em `inviab.log` para conferir nível, quantidade de folgas, limites transferidos e resultado de cada tentativa.

### Editor e validação estática

Use `sincro -deck "caminho/do/deck"` para abrir o editor. Selecione um arquivo na barra lateral. Planilhas permitem selecionar abas, editar células e adicionar ou excluir linhas; JSON e YAML têm edição de texto. Para modificar parâmetros de UHE ou UTE, utilize a planilha de alterações. O botão **Salvar alterações** grava o arquivo selecionado.

O comando `sincro -validar deck` lê os cadastros, as séries e as alterações vigentes, verifica referências e monta o PL em memória. Identifica limites contraditórios, linhas incompatíveis com limites de variáveis e diferenças de escala entre coeficientes de uma linha. A verificação é estática e não exige solver; a viabilidade conjunta depende da resolução do despacho. O código de saída é 1 para erros e 0 para sucesso ou apenas avisos.

### Séries temporais e alterações cadastrais

| Arquivo | Convenção |
| :--- | :--- |
| `entradas/demanda.xlsx`, `entradas/renovaveis.xlsx` | Aba `Series`: `COD`, `DATA_I`, `DATA_F`, `VALOR` (MW). Início inclusivo e fim exclusivo. |
| `entradas/vazoes.xlsx`, `entradas/defluencias.xlsx` | `COD`, `DATA_I`, `DATA_F` e `VAZ_INCR` ou `VAZ_DFL` (m³/s). Extremidades inclusivas. |
| `entradas/alterar_hidro.xlsx`, `entradas/alterar_term.xlsx` | `COD`, `PARAM`, `VALOR`, `DATA_I`, `DATA_F`. Extremidades inclusivas; a última linha vigente prevalece. |
| `entradas/discretizacao.xlsx` | Grade temporal com `PER`, `DUR` e `PATAMAR`. |

Utilize datas e horas do Excel em horas inteiras. Nas séries com fim exclusivo, uma única hora é declarada informando o início da hora seguinte em `DATA_F`. Nas séries com fim inclusivo, repita o horário nas duas colunas. Decks anteriores com coluna `PER` continuam aceitos para vazões e defluências.

Na demanda, `COD` identifica um submercado real de `sistema/sub.yaml`. Na oferta renovável, identifica uma usina de `sistema/unsi.yaml`, com `SUB`, `NOME` e `HABILITA_CORTE`. Cada código deve ter cobertura horária no horizonte. Usinas com o mesmo nome podem ter séries independentes quando os códigos diferem.

Nas alterações cadastrais, uma data em branco estende aquele lado da vigência até o limite do estudo. Fora da vigência, volta a valer o cadastro ou outra linha ainda vigente. A opção `HABILITA_MOD_HIDRO` controla a leitura das alterações hidráulicas. Por exemplo, uma linha `COD=1`, `PARAM=GTMIN`, `VALOR=640` com início e fim às 08h estabelece uma inflexibilidade de 640 MW apenas nessa hora. O estado inicial térmico está em `term_init.xlsx`.

### Grupos elétricos e restrições LPP

Em `sistema/grupos_eletricos.yaml`, declare os códigos cujas gerações devem ser somadas. Um grupo pode reunir diferentes tecnologias. Cada par em `GERH_GRUPO` identifica uma UHE e seu grupo de máquinas.

```yaml
GERACAO_MONITORADA:
  RENOVAVEIS: [1641, 1642]
  GERT: [110]
  GERH: [169]
  GERH_GRUPO: [[66, 1]]
```

Use `GRUPO("GERACAO_MONITORADA")` em expressões de `restricoes_eletricas.yaml` ou no controle ou alvo de `restricoes_lpp.yaml`. Por exemplo, `0.5 * GRUPO("GERACAO_MONITORADA") + INT(1,3)`. Os cortes LPP se aplicam às horas do estudo enquanto a família estiver habilitada.

### Contratos de importação e exportação

Em `sistema/contratos.yaml`, cada código identifica uma compra (`CI`) ou venda (`CE`) e seu submercado. Exemplo:

```yaml
65:
  NOME: Compra fronteira
  TIPO: CI
  SUB: 1
  INICIAL: 20
```

Em `entradas/contratos.xlsx`, aba `LIM`, declare uma linha por contrato e vigência, com extremidades inclusivas:

| COD | DATA_I | DATA_F | LINF | LSUP | PRECO | RAMPA_DESCIDA | RAMPA_SUBIDA |
|---|---|---|---:|---:|---:|---:|---:|
| 65 | 01/01/2026 00:00 | 01/01/2026 02:00 | 10 | 50 | 120 | 5 | 10 |

`LINF` e `LSUP` estão em MW, `PRECO` em R$/MWh e rampas em MW/h. Mínimo em branco vale zero; máximo ou rampa em branco deixa o limite livre. Fora das vigências, o despacho é zero. Informe `INICIAL` em MW para rampas na primeira hora. Compras aumentam o custo e vendas geram receita. Use `CONTRATO(65)` para referenciar o despacho positivo em uma expressão elétrica.

### Médias hidráulicas por patamar

Declare `TIPO: MEDIA`, `INTERVALO: PATAMAR` e `EXPR` no YAML. Na aba `LIM` de `restricoes_hidraulicas.xlsx`, informe `COD`, `DATA_I`, `DATA_F`, `LINF`, `LSUP` e `PATAMAR` (inteiro positivo). Cada linha limita a média das horas daquele patamar na vigência inclusiva. A classificação vem exclusivamente de `entradas/discretizacao.xlsx`. A grade deve cobrir o horizonte sem lacunas ou sobreposições e cada vigência ativa deve estar totalmente contida nele. Patamar ausente gera erro. `INTERVALO: PERIODO` (padrão) preserva a média convencional. Deixe `PATAMAR` em branco nos demais tipos. Decks com o campo `HORAS` da implementação anterior devem ser reconvertidos.

### Volume de espera para controle de cheias

Declare as UHEs em `sistema/controle_cheias.yaml`, por exemplo `1: {NOME: CAMARGOS}`. Em `entradas/volume_espera.xlsx`, aba `Series`, use `COD`, `DATA_I`, `DATA_F` e `VALOR`. Início inclusivo e fim exclusivo. Fora das vigências, vale o limite ordinário de armazenamento.

Informe em `VALOR` o percentual máximo de volume útil que pode ficar armazenado, de 0 a 100. Com volumes mínimo e máximo de 20 e 120 hm³, o valor 80 estabelece teto de 100 hm³ e reserva 20 hm³ para amortecer cheias. O teto considera os volumes vigentes após alterações cadastrais. Declarar uma UHE a fio d'água, inclusive quando ela passa a essa condição durante o estudo, gera erro.

## Conversão de decks

Os conversores geram casos no formato SINCRO. A conversão não implica equivalência matemática ou operacional com os modelos de origem: discretização, representação hidráulica, rede elétrica e acoplamento podem diferir.

### Regularização e folgas na conversão

Os conversores DECOMP, DESSEM e híbrido herdam os padrões de `deck/config.json` (24 horas e `ADAPTATIVA` nesta versão). Para alterar apenas o caso gerado, acrescente as opções ao comando de conversão.

```powershell
sincro -converter dessem "DS" -o "caso" --limite-horas-regularizacao 12 --estrategia-folgas COMPLETA
```

O limite deve ser finito e não negativo. Com zero, apenas UHEs sem volume útil podem ter armazenamento fixo. A classificação ocorre na montagem do modelo, considerando todas as vigências, restrições de volume e metas. As estratégias disponíveis são `ADAPTATIVA` e `COMPLETA`.

O volume inicial informado no UH prevalece, inclusive 0%. Para UH em branco com volume útil positivo, o conversor usa o volume de referência do HIDR em hm³ e calcula `VUTIL` em percentual com os limites vigentes no início do estudo. O conversor avisa quando usa essa referência e interrompe a conversão se ela estiver fora dos limites. Sem volume útil, o campo vazio gera 0%. No híbrido, o UH, o cadastro e as alterações seguem as fontes selecionadas no mapa.

### Cortes da FCF

```powershell
sincro -converter cortes "C:\DESSEM\janeiro"
```

Aceita pasta ou ZIP do DESSEM e grava `cortes_decomp.yaml` no diretório atual. Use `-o` para escolher o destino e `sincro -converter cortes --help` para consultar opções de estágio, nó e substituição de arquivo. A FCF deve corresponder ao instante de acoplamento ao final do horizonte do estudo.

### DECOMP

```powershell
sincro -converter decomp DC202612-sem1 --discretizacao discretizacao.xlsx -o SINCRO-DC202612-sem1
```

O conversor lê a revisão indicada por `caso.dat`. A planilha exige `ESTAGIO` (sequencial a partir de 1), `PER` (data e hora do Excel), `DUR` (horas inteiras) e `PATAMAR` (1, 2 ou 3). A grade inicia às 00h da data DT, com intervalos consecutivos. A conversão descarta o estágio mensal com aviso, mesmo se a última semana atravessar o fim do mês civil.

As afluências vêm de `vazoes.rvX`. Usos consultivos identificam irrigação por `ORIGEM=TI` e incrementos negativos por `ORIGEM=VAZ_INCR`. O cadastro usa as UH de curto prazo; AC alimenta as alterações hidráulicas; CT/TG fornecem GTMIN, disponibilidade e CVU por estágio e patamar. Os parques equivalentes de `renovaveis.csv` e as parcelas de MMGD dos registros PQ recebem códigos próprios. A conversão expande aliases, fórmulas especiais e RE/LU/FU. HQ, RQ e limites de vertimento UH são médias por patamar; HV se aplica ao encerramento dos estágios completos. IA fornece capacidades físicas de intercâmbio; VE e HE não são convertidos nessa modalidade.

O caso horário usa produtibilidade hidráulica constante por estágio e a rede do SINCRO. UH marcadas `NW` pertencem ao acoplamento de médio prazo. FD e MP ficam fora do cadastro; o parque térmico vem de CT e a FCF é desabilitada. A comparação com o DECOMP deve considerar essas diferenças.

Referências: [Manual do Usuário DECOMP](https://cepel.br/wp-content/uploads/2022/05/DECOMP_ManualUsuario_v31-Dez2021.pdf) · [CEPEL — restrições elétricas especiais](https://see.cepel.br/manual/libs/latest/restricoes_operativas/restricoes_eletrica/restricoes_eletrica.html).

### DESSEM

```powershell
sincro -converter dessem DS_CCEE_012026_SEMREDE_RV0D01 -o SINCRO-DESSEM
```

O deck DESSEM deve estar descompactado. A conversão usa os registros TM a partir do início do DADVAZ e gera estágios de uma hora. Duas meias-horas contribuem igualmente; estágios de várias horas repetem seus parâmetros. Valores distintos são ponderados pela duração. Na transição de patamares dentro da hora, o rótulo corresponde à primeira meia-hora. Use `--discretizacao arquivo.xlsx` para fornecer uma grade que comece no início do estudo.

Os fatores FE utilizam o despacho horário dos contratos CI/CE, inclusive nas LPP dependentes. A conversão lê CI, CE e os fatores FE do ENTDADOS; rampas percentuais são convertidas em MW/h pelo limite superior vigente. Para registros referidos a barras, forneça `--mapa-barras barras.yaml` (por exemplo `1234: 1`).

Na janela anterior ao estudo, cada ligação hidráulica utiliza o TVIAG declarado. Horas com DEFANT incompleto geram alerta; a média das meias-horas disponíveis é utilizada e horas inteiramente ausentes são omitidas. O modelo usa zero para defluência histórica ausente.

O conversor preenche o cadastro de controle de cheias e a série de volume de espera a partir dos registros VE. Limites declarados nas meias-horas são projetados na grade horária por média. Uma vigência somente na última meia-hora do dia limita o armazenamento ao final da hora das 23h.

### Conversão híbrida DECOMP/DESSEM

```powershell
sincro -converter hibrido "C:\estudos\projeto"
```

Coloque os decks descompactados, a discretização e o [mapa de origens de exemplo](https://github.com/Abonvicine/SINCRO/blob/main/referencias/mapa_conversor.yaml) na pasta do projeto. Ajuste os caminhos em `decks` e `discretizacao` e escolha `DECOMP` ou `DESSEM` em cada entrada de `etapas`. O comando valida os arquivos gerados e publica o estudo em `projeto/caso_sincro`, com uma cópia do mapa. Para repetir, use um destino livre.

O mapa separa cadastro hidráulico, modificações e estado inicial. A demanda inclui ANDE; renováveis incluem UNSI e suas séries; a etapa elétrica reúne expressões e parâmetros associados, incluindo RSTLPP quando a fonte é DESSEM. Limites de CT/UT e IA acompanham as escolhas de térmicas e rede. A discretização vem da planilha do projeto; configurações do solver e penalidades vêm do modelo padrão.

Os dados devem cobrir as datas da grade. Dados semanais usam o patamar numérico da planilha. A representação térmica é agregada por usina, com CVU único; vínculos de unidade incompatíveis e postos sem previsão geram erro. Lacunas no histórico de defluências geram alerta. Na afluência regularizada do DADVAZ, o balanço considera que a contribuição das defluências a montante já está incluída.

Quando uma renovável pertence ao outro deck, declare uma expressão equivalente em `equivalencias.renovaveis`. Para FE, utiliza-se o contrato do DESSEM, salvo substituição explícita em `equivalencias.contratos`. O mapa híbrido aceita `equivalencias.barras_submercados`. A correspondência exige identificação física das entidades: códigos iguais podem designar entidades distintas. Os cortes da FCF vêm do par MAPCUT/CORTDECO; sem esses arquivos, a FCF fica desabilitada.

Referência: [Manual do Usuário DESSEM, seção DADVAZ](https://www.cepel.br/wp-content/uploads/2025/05/DESSEM_ManualUsuario_v21.pdf#page=46).

## Resultados

Os resultados são gravados em `deck/saidas/` (ou `deck/saidas/validacao/`, no modo de validação).

| Arquivo | Conteúdo |
| :--- | :--- |
| `hidro.xlsx` | Operação individualizada das hidrelétricas. |
| `termicas.xlsx` | Despacho termelétrico. |
| `intercambio.xlsx` | Intercâmbios entre submercados. |
| `balanco_submercado.xlsx` | Balanços de potência por submercado. |
| `sae.xlsx` | Operação dos sistemas de armazenamento. |
| `contratos.xlsx` | Despacho, preço e custo líquido de contratos. |
| `cmo.xlsx` | Custos marginais de operação horários. |
| `valor_agua.xlsx` | Valor da água e informações econômicas das UHEs. |
| `highs.log` | Registro da resolução dos PLs. |
| `inviab.log` | Diagnóstico, relaxações e checkout final. |

O CMO calculado pelo SINCRO não equivale automaticamente ao PLD publicado pela CCEE. Estudos com dados verificados ou previsão perfeita não são diretamente comparáveis à programação oficial ex ante sem compatibilizar as condições de simulação.

### Conferência do despacho final

```powershell
sincro -checkout ./deck
```

O checkout confere o atendimento das restrições originais e dos limites de variáveis. O terminal agrupa as ocorrências por classe, indicando restrição, lado violado, limite, valor realizado e magnitude. A comparação usa `TOL_RELAXACAO` nas unidades de cada linha; restrições inativas ficam fora da contagem.

O comando lê o registro salvo em `saidas/inviab.log` (ou `saidas/validacao/inviab.log`). Sem esse registro, um caso sem resultados ou com resultados de versão anterior é resolvido em pasta temporária, usando as entradas atuais. O código de saída é 0 para atendimento integral, 2 quando há violações e 1 para erro ou valores indeterminados.

## Validação e desempenho

Durante o desenvolvimento da v0.2.0, foram reportados 123 testes unitários aprovados. O projeto também foi submetido a estudos de despacho de 168 estágios horários com FPHA e FCF, utilizando HiGHS 1.16.0.

### Benchmark de desenvolvimento

A comparação abaixo utiliza duas rodadas de desenvolvimento com horizonte de 168 horas, de 28/11/2026 a 04/12/2026, HiPO, seis threads, gap de 10⁻⁹, tolerâncias primal e dual de 10⁻⁶ e crossover habilitado apenas no segundo PL.

| Indicador | Formulação intermediária | Formulação reformulada | Redução |
| :--- | ---: | ---: | ---: |
| Restrições do PL 1 | 1.988.436 | 572.376 | 71,2% |
| Variáveis do PL 1 | 2.575.216 | 1.256.260 | 51,2% |
| Variáveis do PL 1 após presolve | 1.933.203 | 433.310 | 77,6% |
| Colunas adicionais no PL penalizado | 1.483.002 | 253.164 | 82,9% |
| Tempo de solver — PL 1 | 2.181,76 s | 320,22 s | 85,3% |
| Tempo acumulado do solver | 5.936,12 s | 2.450,70 s | 58,7% |

A formulação reformulada obteve status ótimo no problema ajustado, sem déficit de energia, com erro primal-dual final de aproximadamente 4,22 × 10⁻¹⁶. O checkout identificou desvios remanescentes nas restrições hidráulicas originais, com magnitude máxima de aproximadamente 6,47 × 10⁻⁵ hm³. A tentativa de crossover exigiu resolução adicional pelo Simplex dual.

Esses resultados são de desenvolvimento, não constituem um benchmark controlado com equivalência integral de entradas demonstrada e não representam uma comparação direta com a v0.1.0 publicada. Os tempos abrangem apenas o solver, não a montagem do modelo nem a escrita de relatórios. O desempenho depende das características do caso, da configuração e do ambiente computacional. A validação científica comparativa permanece em andamento.

### Limitações conhecidas

- A recuperação de uma base pelo crossover pode apresentar dificuldades numéricas em problemas de grande porte, exigindo refinamento pelo Simplex.
- A proximidade da função objetivo não garante igualdade dos despachos, armazenamentos ou multiplicadores duais.
- A viabilidade do problema original precisa ser avaliada separadamente da otimalidade do problema ajustado.
- A escalabilidade para horizontes mais extensos e a comparação sistemática com os modelos oficiais permanecem em avaliação.

## Estrutura do projeto

```text
SINCRO/
├── core/                  # Formulação matemática e componentes do modelo
├── sincro/
│   ├── cli.py             # Interface de linha de comando
│   ├── terminal.py        # Formatação das mensagens
│   ├── conversores/       # Conversão DECOMP, DESSEM e híbrida
│   ├── dados/             # Leitura e relatórios
│   ├── execucao/          # Preparação, resolução e logs
│   ├── checkout.py        # Conferência das restrições originais
│   ├── painel.py          # Servidor local do painel
│   └── view/              # Interface de visualização
├── deck/
│   ├── entradas/          # Séries e condições iniciais
│   ├── sistema/           # Cadastros, restrições, parâmetros e FCF
│   └── config.json        # Configuração do estudo
├── assets/                # Identidade visual
├── tests/                 # Testes unitários
├── CITATION.cff           # Metadados de citação científica
├── pyproject.toml         # Metadados e empacotamento
└── main.py                # Execução do deck padrão
```

## Roadmap

- [x] Núcleo de despacho hidrotérmico individualizado e horário.
- [x] Representação da FPHA, FCF e SAE.
- [x] Diagnóstico de inviabilidades e resolução em etapas.
- [x] CLI, empacotamento e distribuição versionada inicial.
- [x] Conversores DECOMP, DESSEM e híbrido.
- [x] Restrições LPP, contratos CI/CE e controle de cheias.
- [x] Editor de decks, validação estática e checkout.
- [x] Redução estrutural do PL e redução de hiperplanos da FPHA.
- [ ] Consolidação da robustez numérica e da configuração dos solvers.
- [ ] Avaliação sistemática da escalabilidade para horizontes extensos.
- [ ] Validação comparativa com os modelos oficiais e dados da operação.
- [ ] Ampliação da documentação, dos testes e da automação da publicação.
- [ ] Consolidação da primeira versão estável.

## Como citar

Caso utilize o SINCRO em pesquisas, cite a versão específica utilizada no estudo. Os metadados estão disponíveis em [CITATION.cff](https://github.com/Abonvicine/SINCRO/blob/main/CITATION.cff).

> BONVICINE, Angelo. *SINCRO — Simulador Individualizado e Cronológico da Operação*. Versão 0.2.0. Zenodo, 2026. Software. DOI: [10.5281/zenodo.25074326](https://doi.org/10.5281/zenodo.25074326).

Autor: [Angelo Bonvicine — ORCID 0009-0006-1376-786X](https://orcid.org/0009-0006-1376-786X).

O registro científico do software está disponível no [Zenodo](https://doi.org/10.5281/zenodo.25074326). Para garantir a reprodutibilidade, utilize o DOI correspondente à versão empregada no estudo.

## Pesquisa e colaboração

Sugestões, discussões metodológicas e relatos de inconsistências são bem-vindos pelo [repositório](https://github.com/Abonvicine/SINCRO) e pela página de [issues](https://github.com/Abonvicine/SINCRO/issues). As versões distribuídas podem ser consultadas no [PyPI](https://pypi.org/project/sincro/) e nas [releases do GitHub](https://github.com/Abonvicine/SINCRO/releases).

## Licença

O código-fonte do SINCRO é disponibilizado sob a [licença Apache 2.0](https://github.com/Abonvicine/SINCRO/blob/main/LICENSE).

Copyright © 2026 Angelo Bonvicine.

O nome SINCRO, seu logotipo e sua identidade visual não estão abrangidos pela licença do código-fonte, permanecendo reservados os respectivos direitos. Dados e materiais provenientes de terceiros estão sujeitos às condições estabelecidas por suas fontes.

O SINCRO é um software de pesquisa independente, disponibilizado sem garantias, conforme os termos da licença. Consulte também o arquivo [NOTICE](https://github.com/Abonvicine/SINCRO/blob/main/NOTICE).

<p align="center">
  <img src="https://raw.githubusercontent.com/Abonvicine/SINCRO/main/assets/sincro-icon.png" alt="Símbolo SINCRO" width="64"><br>
  <strong>SINCRO</strong><br>
  Simulador Individualizado e Cronológico da Operação
</p>
