<p align="center">
  <img src="assets/sincro-banner.png" alt="SINCRO — Simulador Individualizado e Cronológico da Operação" width="100%">
</p>

<h1 align="center">SINCRO</h1>
<p align="center"><strong>Simulador Individualizado e Cronológico da Operação</strong></p>
<p align="center">
  <img src="https://img.shields.io/badge/status-Alpha-D90050" alt="Status: Alpha">
  <a href="https://pypi.org/project/sincro/"><img src="https://img.shields.io/pypi/v/sincro?color=06234D" alt="Versão no PyPI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licen%C3%A7a-Apache%202.0-06234D" alt="Licença Apache 2.0"></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-06234D" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/otimiza%C3%A7%C3%A3o-Pyomo%20%7C%20HiGHS-00A9F4" alt="Pyomo e HiGHS">
  <img src="https://img.shields.io/badge/resolu%C3%A7%C3%A3o-hor%C3%A1ria-06234D" alt="Resolução horária">
</p>

<p align="center">
  <a href="#sobre">Sobre</a> ·
  <a href="#funcionalidades">Funcionalidades</a> ·
  <a href="#como-executar">Como executar</a> ·
  <a href="#resultados">Resultados</a> ·
  <a href="#validação-da-versão-010">Validação</a> ·
  <a href="#roadmap">Roadmap</a>
</p>

## Sobre

O **SINCRO** é um modelo computacional de otimização destinado à simulação individualizada e cronológica da operação do Sistema Interligado Nacional (SIN). Sua formulação representa o despacho hidrotérmico em resolução horária, considerando as características operativas dos recursos energéticos e as interdependências espaciais e temporais do sistema.

Desenvolvido em Python, com o uso do [Pyomo](https://www.pyomo.org/) e do solver [HiGHS](https://highs.dev/), o modelo permite realizar estudos retrospectivos e prospectivos, avaliar cenários operativos e investigar a formação do custo marginal de operação (CMO) a partir de diferentes configurações físicas, econômicas e hidrológicas.

O projeto é desenvolvido no contexto de pesquisa de mestrado e encontra-se em fase de **pré-produção e validação (Alpha)**. A primeira versão, **0.1.0**, foi publicada em 3 de dezembro de 2026 e está disponível no [PyPI](https://pypi.org/project/sincro/0.1.0/), com uma [pré-release correspondente no GitHub](https://github.com/Abonvicine/SINCRO/releases/tag/v0.1.0), sujeita à visibilidade do repositório.

O SINCRO não é um modelo oficial utilizado para a formação do PLD nem substitui os modelos empregados nos processos oficiais do setor elétrico brasileiro.

## Funcionalidades

| Componente | Representação |
| :--- | :--- |
| Hidrelétricas | Reservatórios individualizados, balanços hídricos, cascatas, tempos de viagem, evaporação, usos consultivos, desvios e bombeamentos. |
| Produção hidráulica | Produtibilidade constante ou função de produção hidráulica aproximada por hiperplanos (FPHA), com representação de perdas, canal de fuga, afogamento e engolimento máximo. |
| Termelétricas | Despacho individualizado, custos variáveis unitários, limites de geração e inflexibilidades. |
| Renováveis | Geração agregada por fonte e submercado, com possibilidade de corte configurável. |
| Armazenamento | Sistemas de armazenamento de energia (SAE), com limites de potência, energia e rendimento. |
| Rede elétrica | Balanços de potência por submercado, limites de intercâmbio e restrições elétricas adicionais. |
| Política operativa | Metas de armazenamento ou função de custo futuro (FCF), com cortes de Benders importados de estudos do DECOMP e tratamentos de acoplamento. |
| Diagnóstico | Identificação de inviabilidades, relaxações rastreáveis e controle independente das tolerâncias numéricas. |

### Estratégia de solução

O núcleo do modelo utiliza programação linear (PL). A função objetivo considera os custos imediatos de operação, o custo futuro quando habilitado e as penalidades associadas à operação.

O SINCRO permite diferentes sequências de execução. No modo direto, com o último PL sem folgas, a estratégia de solução é composta por duas etapas:

1. **PL com folgas penalizadas:** identifica violações e determina os ajustes necessários para a reconstrução das restrições.
2. **PL com restrições ajustadas:** resolve o despacho sem as variáveis de folga transferidas, permitindo a análise dos resultados e dos multiplicadores duais.

A otimalidade do segundo PL refere-se ao problema ajustado. As relaxações e os resíduos numéricos devem ser avaliados para verificar a consistência física da solução.

## Como executar

### Pré-requisitos

- Python 3.10 ou superior (ambiente de referência em Windows).
- As dependências Python (Pyomo, HiGHS, NumPy, pandas, PyYAML, openpyxl e typing_extensions) são instaladas automaticamente pelo pip.
- Dados cadastrais e séries de entrada compatíveis com o horizonte escolhido.
- Versão do HiGHS compatível com o método de solução selecionado. O método HiPO foi utilizado nos testes de pré-produção.

### Instalação pelo PyPI (recomendada)

```bash
python -m pip install sincro
```

Para instalar especificamente a versão 0.1.0:

```bash
python -m pip install sincro==0.1.0
```

Recomenda-se utilizar um ambiente virtual dedicado. No Windows PowerShell, por exemplo:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install sincro
```

Após a instalação, consulte os comandos disponíveis:

```bash
sincro --help
```

Em um diretório de trabalho sem um deck existente, o fluxo básico no Windows PowerShell é:

```powershell
sincro -template
Expand-Archive -Path deck_modelo.zip -DestinationPath .
sincro -run ./deck
sincro -view ./deck/saidas
```

O deck modelo contém os arquivos necessários para o estudo de exemplo. A instalação pelo PyPI não exige acesso ao repositório de desenvolvimento. Caso o comando `sincro` não seja encontrado, verifique se o ambiente virtual está ativo ou se o diretório de executáveis do Python está no PATH. Se a ativação estiver bloqueada pela política do PowerShell, é possível chamar diretamente `.\.venv\Scripts\python.exe` e `.\.venv\Scripts\sincro.exe`.

### Instalação para desenvolvimento

Com acesso ao repositório, clone-o e crie um ambiente virtual:

```bash
git clone https://github.com/Abonvicine/SINCRO.git
cd SINCRO
python -m venv .venv
```

No Prompt de Comando do Windows:

```cmd
.venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -e .
```

No PowerShell, a ativação é feita com `.\.venv\Scripts\Activate.ps1`.

Com esse ambiente ativo, o comando `sincro` fica disponível em qualquer diretório.

Para executar os testes unitários na raiz do repositório:

```bash
python -m unittest discover -s tests -v
```

### Preparação do estudo

Execute `sincro -template` no diretório onde deseja criar `deck_modelo.zip`. Extraia o ZIP para obter a pasta `deck/` com `config.json`, `entradas/` e `sistema/`. Execute `sincro -run "./deck"` para gerar as primeiras saídas. O comando de template preserva um ZIP de mesmo nome que já exista no destino.

Abra o editor local de entradas com `sincro -deck "caminho/do/deck"`. Escolha um arquivo na barra lateral. Planilhas permitem selecionar abas, editar células e adicionar ou excluir linhas. JSON e YAML têm edição de texto. Para alterar parâmetros de UHE ou UTE, abra o cadastro e siga o atalho para a respectiva planilha de alterações. O botão **Salvar alterações** grava o arquivo selecionado. Use `--porta` para escolher a porta, `--sem-navegador` para exibir apenas o endereço e Ctrl+C para encerrar o servidor.

Execute `sincro -validar deck` para conferir o horizonte completo antes do despacho. O comando lê os cadastros, as séries e as alterações vigentes, verifica referências e monta o PL em memória. Ele identifica limites contraditórios, linhas incompatíveis com os limites das variáveis e diferenças de escala entre coeficientes da mesma linha. Os diagnósticos aparecem no terminal, com código de saída 1 para erros e 0 para sucesso ou apenas avisos. A verificação é estática e dispensa o solver. A viabilidade conjunta de todas as restrições depende do despacho.

Copie a pasta `deck/` para criar outro estudo. Em cada deck, configure o horizonte, a modelagem e o solver em `config.json`. Coloque as séries temporais em `entradas/` e os cadastros em `sistema/`.

As planilhas `entradas/alterar_hidro.xlsx` e `entradas/alterar_term.xlsx` recebem uma alteração por linha. Informe o código da usina em `COD`, o campo do cadastro em `PARAM` e o novo valor em `VALOR`. As datas `DATA_I` e `DATA_F` são inclusivas e usam horas inteiras. Uma data em branco estende aquele lado da vigência até o limite do estudo. Se houver sobreposição para a mesma usina e campo, prevalece a última linha vigente. Fora do intervalo, volta a valer o cadastro ou outra linha ainda vigente. A opção `HABILITA_MOD_HIDRO` controla a leitura das alterações hidráulicas.

Por exemplo, uma linha com `COD=1`, `PARAM=GTMIN`, `VALOR=640` e as duas datas em `01/01/2026 08:00` estabelece inflexibilidade de 640 MW apenas às 8h. O cadastro térmico de base traz `GTMIN=0`. A planilha `term_init.xlsx` contém o estado inicial e o tempo de permanência.


Em `entradas/vazoes.xlsx` (vazão incremental, `VAZ_INCR`) e `entradas/defluencias.xlsx` (defluência histórica, `VAZ_DFL`), cada linha declara uma vazão em m³/s para a UHE identificada por `COD`. Use datas e horas do Excel em `DATA_I` e `DATA_F`. As duas extremidades são inclusivas. Uma vigência das 08h às 10h cobre 08h, 09h e 10h. A próxima vigência da mesma UHE pode começar às 11h. Para declarar uma única hora, repita o horário nas duas colunas. Decks anteriores com a coluna `PER` continuam aceitos.

Exemplo de um **trecho** de configuração (preserve os demais campos do arquivo):

```json
{
    "NOME_ESTUDO": "Estudo de teste pré-produção",
    "PER_INI": "01/01/2026 00:00",
    "PER_FIM": "06/01/2026 23:00",
    "MODO_VALIDACAO": false,
    "SEQUENCIA_EXECUCAO": "DIRETO",
    "SOLVER": "appsi_highs",
    "METODO_LP": "hipo",
    "NUMERO_THREADS": 6,
    "PROD_HIDR": "FPHA",
    "PRECISAO_NUMERICA": 1e-8,
    "GAP_CONVERGENCIA": 1e-7,
    "TOL_VIABILIDADE_PRIMAL": 1e-7,
    "TOL_VIABILIDADE_DUAL": 1e-7,
    "TOL_RELAXACAO": 1e-6
}
```

Os comandos aceitam caminhos absolutos ou relativos ao diretório atual. Use aspas quando o caminho contiver espaços.

```powershell
sincro -run "C:\estudos\deck janeiro"
sincro -converter cortes "C:\DESSEM\janeiro"
sincro -view "C:\estudos\deck janeiro\saidas"
```

O conversor aceita uma pasta ou um ZIP do DESSEM e grava `cortes_decomp.yaml` no diretório atual. Para escolher o destino, use `-o "C:\estudos\deck janeiro\sistema\cortes_decomp.yaml"`. Para consultar as opções de estágio, nó e substituição de arquivo, execute `sincro -converter cortes --help`.

### Converter um caso semanal DECOMP

Na pasta que contém o deck e a planilha, execute

```powershell
sincro -converter decomp DC202612-sem1 --discretizacao discretizacao.xlsx -o SINCRO-DC202612-sem1
```

O comando lê a revisão indicada por `caso.dat` e grava o caso em uma pasta nova. A planilha exige `ESTAGIO` (sequencial a partir de 1), `PER` (data e hora do Excel), `DUR` (horas inteiras) e `PATAMAR` (1, 2 ou 3). O primeiro intervalo começa às 00h da data DT. Os intervalos são consecutivos. O arquivo de vazões informa quantas semanas de sete dias antecedem o estágio mensal. A conversão descarta o estágio mensal com aviso, mesmo quando a última semana atravessa o fim do mês civil.

As previsões de afluência vêm de `vazoes.rvX`. A planilha de usos consultivos identifica as retiradas de irrigação por `ORIGEM=TI` e os incrementos negativos por `ORIGEM=VAZ_INCR`. O cadastro de geração usa as UH de curto prazo. Os registros AC alimentam a planilha de alterações hidráulicas. Os registros CT/TG fornecem GTMIN, disponibilidade e CVU por estágio e patamar na planilha térmica. Os parques equivalentes de `renovaveis.csv` e as parcelas de MMGD dos registros PQ têm códigos próprios. A conversão expande os aliases elétricos, as fórmulas especiais e as RE/LU/FU. As restrições HQ, RQ e de vertimento UH são médias por patamar. Os limites HV de volume útil se aplicam ao encerramento dos estágios completos. Os registros VE não são convertidos. IA fornece a capacidade física de intercâmbio. HE é omitido da conversão.

O caso horário usa produtividade hidráulica constante por estágio e a representação de rede do SINCRO. As usinas UH marcadas `NW` pertencem ao acoplamento de médio prazo. O conversor deixa FD e MP fora do cadastro, usa o parque térmico dos CT e desabilita a FCF. O objetivo do despacho horário cobre o custo no horizonte convertido. A comparação de resultados com o DECOMP deve considerar também suas perdas de rede, função de produção e acoplamento de médio prazo. [Manual do Usuário DECOMP, capítulos 3.4 e 3.7](https://cepel.br/wp-content/uploads/2022/05/DECOMP_ManualUsuario_v31-Dez2021.pdf) · [CEPEL, restrições elétricas especiais](https://see.cepel.br/manual/libs/latest/restricoes_operativas/restricoes_eletrica/restricoes_eletrica.html)

### Conversão do DESSEM

Para converter somente o deck DESSEM descompactado, use

```powershell
sincro -converter dessem DS_CCEE_012026_SEMREDE_RV0D01 -o SINCRO-DESSEM
```

O conversor lê os estágios TM a partir do início do DADVAZ e gera um estágio SINCRO de uma hora para cada hora do horizonte. Duas meias-horas contribuem igualmente para o valor horário. Um estágio de várias horas repete seu parâmetro em cada hora. Havendo valores numéricos distintos dentro desse estágio, usa-se sua média ponderada pela duração. Na transição entre patamares na mesma hora, o rótulo corresponde à primeira meia-hora. Use `--discretizacao arquivo.xlsx` para fornecer uma grade que comece no início do estudo. Os fatores FE das restrições elétricas usam o despacho horário dos contratos CI/CE, inclusive nas LPP dependentes. Na janela anterior ao estudo, cada ligação entre UHE usa o tempo TVIAG declarado. Horas com DEFANT incompleto geram alerta. A planilha recebe a média das meias-horas disponíveis e omite horas inteiramente ausentes. O modelo usa zero para uma defluência histórica ausente.

### Conversão híbrida DECOMP e DESSEM

```powershell
sincro -converter hibrido "C:\estudos\projeto"
```

Coloque os dois decks descompactados, a discretização e o [mapa de origens de exemplo](referencias/mapa_conversor.yaml) na pasta do projeto. Ajuste os caminhos em `decks` e `discretizacao` e escolha `DECOMP` ou `DESSEM` em cada uma das 15 entradas de `etapas`. O comando valida os arquivos gerados e publica o estudo em `projeto/caso_sincro`, com uma cópia do mapa usado. Para repetir, indique um projeto com destino livre.

O mapa separa o cadastro hidráulico das modificações e do estado inicial. A etapa de demanda inclui a carga da ANDE. A etapa de renováveis inclui o cadastro UNSI e suas séries. A etapa elétrica reúne as expressões e os parâmetros dos quais elas dependem, incluindo RSTLPP quando a fonte é DESSEM. Limites próprios de CT/UT e IA acompanham as escolhas de térmicas e rede. A discretização vem sempre da planilha do projeto. Configurações do solver e penalidades próprias do SINCRO vêm do modelo padrão.

Dados operativos precisam cobrir as datas da grade. O exemplo usa o cadastro de elevatórias USIE do DESSEM de janeiro e os dados operativos do DECOMP de dezembro. Dados semanais usam o patamar numérico da planilha. Séries de potência do DESSEM usam a média das duas meias-horas. A representação térmica é agregada por usina, com CVU único. Vínculos de unidade incompatíveis com essa representação e postos sem previsão geram erro. Lacunas no histórico de defluências do DESSEM geram alerta. Na afluência regularizada do DADVAZ, o balanço considera que a contribuição das defluências a montante já está incluída. [Manual do Usuário DESSEM, seção DADVAZ](https://www.cepel.br/wp-content/uploads/2025/05/DESSEM_ManualUsuario_v21.pdf#page=46)

Quando uma renovável pertence ao outro deck, declare a expressão equivalente em `equivalencias.renovaveis`. Para FE, a conversão usa o contrato do DESSEM. Uma entrada explícita em `equivalencias.contratos` substitui a expressão desse fator FE. Cada entrada associa o código inteiro na fonte da restrição a uma expressão com os códigos do caso resultante. Essa correspondência requer conhecer a entidade física. Números iguais nos dois decks podem designar entidades distintas. A origem dos cortes usa o par MAPCUT/CORTDECO. A FCF fica desabilitada quando o deck DECOMP selecionado não fornece esses arquivos.

### Estrutura do projeto

```text
SINCRO/
├── core/                  # Formulação matemática e componentes do modelo
├── sincro/
│   ├── cli.py             # Comandos do terminal
│   ├── terminal.py        # Formatação de mensagens
│   ├── conversores/       # Conversão dos cortes e das restrições do DESSEM
│   ├── dados/             # Leitura dos dados e geração dos relatórios
│   ├── execucao/          # Preparação do estudo, resolução e logs
│   ├── painel.py          # Servidor local do painel
│   └── view/              # Interface do painel
├── deck/
│   ├── entradas/          # Séries temporais e condições iniciais
│   ├── sistema/           # Cadastros, restrições, parâmetros e cortes da FCF
│   ├── saidas/            # Resultados e logs do estudo (gerados na execução)
│   └── config.json        # Configuração do estudo
├── assets/                # Identidade visual do projeto
├── tests/                 # Testes unitários
├── pyproject.toml         # Metadados, dependências e empacotamento
└── main.py                # Execução do deck padrão pelo atalho do Windows
```

Os principais dados de entrada incluem demanda, geração renovável, vazões incrementais, defluências históricas, condições iniciais das UHEs e UTEs, modificações cadastrais e limites das restrições. A FCF deve corresponder ao instante de acoplamento ao final do horizonte de estudo.

Em `entradas/demanda.xlsx` e `entradas/renovaveis.xlsx`, a aba `Series` contém `COD`, `DATA_I`, `DATA_F` e `VALOR` (MW). Cada linha vale desde `DATA_I`, inclusive, até `DATA_F`, exclusive. Use datas do Excel em horas inteiras. Para declarar uma única hora, informe como fim o início da hora seguinte. Cada código precisa de um valor por hora do estudo.

Na demanda, `COD` identifica um submercado real de `sistema/sub.yaml`. Na oferta renovável, `COD` identifica a própria usina em `sistema/unsi.yaml`. Cada usina declara um único `SUB`, junto de `NOME` e `HABILITA_CORTE`. Usinas com o mesmo nome têm séries independentes quando seus códigos são distintos.

### Grupos elétricos

Em `sistema/grupos_eletricos.yaml`, declare os códigos cujas gerações devem ser somadas. Um grupo pode reunir várias tecnologias. Cada par em `GERH_GRUPO` identifica uma UHE e seu grupo de máquinas. A renovável usa o submercado declarado em `unsi.yaml`.

```yaml
GERACAO_MONITORADA:
  RENOVAVEIS: [1641, 1642]
  GERT: [110]
  GERH: [169]
  GERH_GRUPO: [[66, 1]]
```

Use `GRUPO("GERACAO_MONITORADA")` em uma expressão de `restricoes_eletricas.yaml` ou em um controle ou alvo de `restricoes_lpp.yaml`. Por exemplo, `0.5 * GRUPO("GERACAO_MONITORADA") + INT(1,3)`. Os cortes das LPP se aplicam a todas as horas do estudo enquanto a família estiver habilitada.

## Resultados

Os resultados são gravados na pasta `deck/saidas/` (ou `deck/saidas/validacao/`, no modo de validação).

| Arquivo | Conteúdo |
| :--- | :--- |
| `hidro.xlsx` | Operação individualizada das usinas hidrelétricas. |
| `termicas.xlsx` | Despacho termelétrico. |
| `intercambio.xlsx` | Intercâmbios de energia entre submercados. |
| `balanco_submercado.xlsx` | Balanços de potência por submercado. |
| `sae.xlsx` | Operação dos sistemas de armazenamento. |
| `cmo.xlsx` | Custos marginais de operação horários. |
| `valor_agua.xlsx` | Valor da água e informações econômicas das UHEs. |
| `highs.log` | Registro da resolução dos problemas de otimização. |
| `inviab.log` | Diagnóstico de inviabilidades e ajustes aplicados. |

Os resultados econômicos devem ser interpretados de acordo com os dados e hipóteses do estudo. Em particular, o CMO calculado pelo SINCRO não equivale automaticamente ao PLD publicado pela CCEE. Estudos com dados verificados e previsão perfeita não são diretamente comparáveis à programação oficial ex ante sem compatibilizar as condições de simulação.

## Validação da versão 0.1.0

- 44 testes unitários aprovados.
- Instalação em ambiente Python 3.10 independente e verificação da disponibilidade do HiGHS.
- Execução completa de um estudo de 144 estágios horários com FPHA e FCF, com despacho ótimo do problema ajustado sem variáveis de folga, após três ajustes de restrições.
- Geração do deck modelo e visualização dos resultados verificadas.
- Publicação experimental no TestPyPI e instalação validada a partir do PyPI oficial, incluindo a disponibilidade do solver e a geração do deck modelo.

O despacho completo foi testado em Windows, com Python 3.10, Pyomo 6.11.0 e HiGHS 1.16.1. Essas verificações demonstram o funcionamento do software no ambiente testado, mas não substituem a validação científica comparativa do modelo nem constituem homologação para uso operativo oficial.

## Roadmap

- [x] Núcleo de despacho hidrotérmico individualizado e horário.
- [x] Representação da FPHA, FCF e sistemas de armazenamento.
- [x] Diagnóstico de inviabilidades e resolução em etapas.
- [x] Empacotamento Python e interface de linha de comando (CLI).
- [x] Testes unitários e distribuição versionada inicial (v0.1.0 — Alpha).
- [x] Publicação inicial no PyPI e registro da pré-release no GitHub.
- [ ] Consolidação da consistência cadastral, das restrições e da qualidade numérica.
- [ ] Validação comparativa com os modelos oficiais e os dados de operação.
- [ ] Automação da importação de decks DESSEM, incluindo cortes e restrições.
- [ ] Ampliação da documentação técnica e da cobertura dos testes.
- [ ] Automação dos testes e do processo de publicação.
- [ ] Consolidação da validação para a primeira versão estável.

## Pesquisa e colaboração

O SINCRO é um projeto de pesquisa em desenvolvimento. Sugestões, discussões metodológicas e relatos de inconsistências são bem-vindos por meio dos recursos de colaboração do [repositório](https://github.com/Abonvicine/SINCRO), conforme as permissões de acesso concedidas.

A versão 0.1.0 pode ser identificada pelo registro no [PyPI](https://pypi.org/project/sincro/0.1.0/) e pela [release v0.1.0](https://github.com/Abonvicine/SINCRO/releases/tag/v0.1.0). A referência bibliográfica definitiva e um identificador persistente (DOI) ainda serão consolidados.

## Restrições elétricas lineares por partes

O cadastro de LPPs permite relacionar limites de intercâmbio com carga e geração a cada hora. Consulte a [metodologia, o inventário do deck DESSEM e a sintaxe das expressões](METODOLOGIA_LPP.md).

## Licença

O código-fonte do SINCRO é disponibilizado sob a [licença Apache 2.0](LICENSE).

Copyright © 2026 Angelo Bonvicine.

O nome SINCRO, seu logotipo e sua identidade visual não estão abrangidos pela licença do código-fonte, permanecendo reservados os respectivos direitos.

Os dados e materiais provenientes de terceiros estão sujeitos às condições de utilização e distribuição estabelecidas por suas respectivas fontes.

O SINCRO é um software de pesquisa independente, disponibilizado sem garantias, conforme os termos da licença. Consulte também o arquivo [NOTICE](NOTICE).

---

<p align="center">
  <img src="assets/sincro-icon.png" alt="Símbolo SINCRO" width="64"><br>
  <strong>SINCRO</strong><br>
  Simulador Individualizado e Cronológico da Operação
</p>

## Contratos de importação e exportação

Em `sistema/contratos.yaml`, cada código inteiro identifica uma compra (`CI`) ou uma venda (`CE`) e seu submercado. O exemplo cadastra uma importação com despacho anterior de 20 MW.

```yaml
65:
  NOME: Compra fronteira
  TIPO: CI
  SUB: 1
  INICIAL: 20
```

Em `entradas/contratos.xlsx`, preencha a aba `LIM` com uma linha por contrato e vigência. As datas são horas inteiras, com início e fim inclusivos. Por exemplo, a linha abaixo permite importar de 10 a 50 MW durante três horas.

| COD | DATA_I | DATA_F | LINF | LSUP | PRECO | RAMPA_DESCIDA | RAMPA_SUBIDA |
|---|---|---|---:|---:|---:|---:|---:|
| 65 | 01/01/2026 00:00 | 01/01/2026 02:00 | 10 | 50 | 120 | 5 | 10 |

`LINF` e `LSUP` usam MW, `PRECO` usa R$/MWh e as rampas usam MW/h. Um mínimo em branco vale zero. Um máximo ou uma rampa em branco deixa o respectivo limite livre. Fora das vigências, o despacho é zero. Informe `INICIAL` em MW quando houver rampa na primeira hora. O preço de compra aumenta o custo e o preço de venda gera receita. O balanço recebe importações e desconta exportações. Use `CONTRATO(65)` para referenciar o despacho positivo em uma expressão elétrica.

O conversor lê CI, CE e os fatores FE do ENTDADOS e aplica a grade TM às séries. Converte rampas percentuais em MW/h usando o limite superior vigente. Para registros referidos a barras de rede, passe `--mapa-barras barras.yaml` ao conversor DESSEM (exemplo de linha: `1234: 1`). O mapa híbrido aceita `equivalencias.barras_submercados`, com a barra como chave e o submercado como valor. A saída `saidas/contratos.xlsx` apresenta despacho, preço e custo líquido por hora e contrato.


### Médias hidráulicas por patamar

Declare `TIPO: MEDIA`, `INTERVALO: PATAMAR` e `EXPR` no YAML.
Na aba `LIM` de `restricoes_hidraulicas.xlsx`, informe `COD`, `DATA_I`,
`DATA_F`, `LINF`, `LSUP` e `PATAMAR` (inteiro positivo). Cada linha
limita a média das horas daquele patamar na vigência inclusiva.
A classificação horária vem exclusivamente de `entradas/discretizacao.xlsx`
(`PER`, `DUR`, `PATAMAR`). A grade deve cobrir o horizonte sem lacunas ou
sobreposições, e cada vigência ativa deve estar totalmente contida nele.
Patamar ausente na vigência gera erro. `INTERVALO: PERIODO` (padrão)
preserva a média convencional; deixe `PATAMAR` em branco nos demais tipos.
Decks com o campo `HORAS` da implementação anterior devem ser reconvertidos.

## Volume de espera para controle de cheias

Declare as UHEs participantes por código em `sistema/controle_cheias.yaml`. Por exemplo, `1: {NOME: CAMARGOS}`. Em `entradas/volume_espera.xlsx`, use a aba `Series` com as colunas `COD`, `DATA_I`, `DATA_F` e `VALOR`. As datas são horas inteiras do Excel. O início é inclusivo e o fim é exclusivo. Fora das vigências, vale o limite ordinário de armazenamento.

Informe em `VALOR` o percentual máximo do volume útil que pode ficar armazenado, de 0 a 100. Para 80%, digite **80**. Com volumes mínimo e máximo de 20 e 120 hm³, o limite de armazenamento é 100 hm³ e ficam disponíveis 20 hm³ para amortecer cheias. O SINCRO recalcula esse teto com os volumes vigentes após as alterações de cadastro. Declarar uma UHE a fio d’água, inclusive quando ela passa a essa condição durante o estudo, gera erro.

O conversor DESSEM preenche os dois arquivos a partir dos registros VE. Ao projetar o VE na grade horária, considera a média dos limites declarados nas meias-horas da hora. Uma vigência só na última meia-hora do dia limita o armazenamento no fim da hora das 23h. [Manual de Metodologia do DESSEM, seção 23.5, equação 23.13](referencias/DESSEM_ManualMetodologia_22.pdf#page=186)

## Conferência do despacho final

Execute `sincro -checkout "caminho/do/deck"` para conferir o atendimento dos limites originais pelo último despacho. O terminal agrupa as linhas por classe e mostra a restrição, o lado violado, o limite, o valor realizado e a magnitude do desvio. A comparação usa `TOL_RELAXACAO` nas unidades de cada linha, após recuperar as unidades originais do PL. Os limites de variáveis também são conferidos. Restrições inativas ficam fora das contagens.

O comando lê o checkout salvo por `sincro -run` em `saidas/inviab.log` (ou `saidas/validacao/inviab.log` em modo de validação). Os números correspondem à execução registrada. Sem esse registro, um deck sem resultados ou com resultados de uma versão anterior é resolvido em pasta temporária, usando as entradas atuais. O código de saída é 0 para atendimento integral, 2 quando há violações e 1 para erro ou valores indeterminados.

## Escalonamento numérico do PL

Em `config.json`, defina `HABILITA_ESCALONAMENTO_PL` como `true` para equilibrar o PL antes de cada chamada ao solver. O padrão é `false`. `FATOR_ESCALA_CUSTO_PL` define quantos reais correspondem a uma unidade monetária do solver. O valor padrão, 1000, mantém a unidade de mil reais usada pelo objetivo do SINCRO. Por exemplo, 5000 expressa o objetivo do solver em unidades de cinco mil reais.

O SINCRO converte os custos e a FCF para a unidade escolhida. Em seguida, calcula o fator de cada coluna pelo inverso da média geométrica entre o menor e o maior coeficiente em módulo, considerando as entradas diferentes de zero. Repete o cálculo para cada linha da matriz já escalonada por coluna. O cálculo usa as restrições e folgas ativas de cada PL, inclusive quando elas mudam entre etapas.

O despacho retorna às unidades físicas antes da medição de violações e da atualização de limites. Os relatórios usam o objetivo original, com os custos em reais ou mil reais conforme o campo, e os duais recuperados, incluindo o CMO em R$/MWh. Quando solicitados ao solver, os custos reduzidos também retornam às unidades do modelo. [Referência metodológica do Cobre](https://docs.cobre-rs.dev/math/lp-layout-and-scaling/)
