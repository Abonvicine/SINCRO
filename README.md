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

Copie a pasta `deck/` para criar outro estudo. Em cada deck, configure o horizonte, a modelagem e o solver em `config.json`. Coloque as séries temporais em `entradas/` e os cadastros em `sistema/`.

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
