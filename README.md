<p align="center">
  <img src="assets/sincro-banner.png" alt="SINCRO — Simulador Individualizado e Cronológico da Operação" width="100%">
</p>

<h1 align="center">SINCRO</h1>
<p align="center"><strong>Simulador Individualizado e Cronológico da Operação</strong></p>
<p align="center">
  <img src="https://img.shields.io/badge/status-pr%C3%A9--produ%C3%A7%C3%A3o-D90050" alt="Status: pré-produção">
  <img src="https://img.shields.io/badge/Python-3.10%2B-06234D" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/otimiza%C3%A7%C3%A3o-Pyomo%20%7C%20HiGHS-00A9F4" alt="Pyomo e HiGHS">
  <img src="https://img.shields.io/badge/resolu%C3%A7%C3%A3o-hor%C3%A1ria-06234D" alt="Resolução horária">
</p>

<p align="center">
  <a href="#sobre">Sobre</a> ·
  <a href="#funcionalidades">Funcionalidades</a> ·
  <a href="#como-executar">Como executar</a> ·
  <a href="#resultados">Resultados</a> ·
  <a href="#roadmap">Roadmap</a>
</p>

## Sobre

O **SINCRO** é um modelo computacional de otimização destinado à simulação individualizada e cronológica da operação do Sistema Interligado Nacional (SIN). Sua formulação representa o despacho hidrotérmico em resolução horária, considerando as características operativas dos recursos energéticos e as interdependências espaciais e temporais do sistema.

Desenvolvido em Python, com o uso do [Pyomo](https://www.pyomo.org/) e do solver [HiGHS](https://highs.dev/), o modelo permite realizar estudos retrospectivos e prospectivos, avaliar cenários operativos e investigar a formação do custo marginal de operação (CMO) a partir de diferentes configurações físicas, econômicas e hidrológicas.

O projeto é desenvolvido no contexto de pesquisa de mestrado e encontra-se em fase de **pré-produção e validação**. Não é um modelo oficial utilizado para a formação do PLD nem substitui os modelos empregados nos processos oficiais do setor elétrico brasileiro.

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
- Pyomo, HiGHS (`highspy`), NumPy, pandas, PyYAML e openpyxl.
- Dados cadastrais e séries de entrada compatíveis com o horizonte escolhido.
- Versão do HiGHS compatível com o método de solução selecionado. O método HiPO foi utilizado nos testes de pré-produção.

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
python -m pip install pyomo highspy numpy pandas pyyaml openpyxl
```

No PowerShell, a ativação é feita com `.\.venv\Scripts\Activate.ps1`.

A lista acima reúne as dependências principais; o manifesto versionado de dependências será consolidado na etapa de empacotamento. A instalação por PyPI e o comando `sincro` ainda não estão disponíveis como distribuição oficial.

### Preparação do estudo

Configure o arquivo `config.json`, preenchendo o horizonte de simulação, as opções de modelagem e os parâmetros do solver. Organize os arquivos de entrada na pasta `Dados de Entrada/` e os cadastros na pasta `sistema/`.

Exemplo de um **trecho** de configuração (preserve os demais campos do arquivo):

```json
{
    "NOME_ESTUDO": "Estudo de teste pré-produção",
    "PER_INI": "01/01/2026 00:00",
    "PER_FIM": "07/01/2026 23:00",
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

Execute a partir da raiz do repositório:

```bash
python main.py
```

### Estrutura do projeto

```text
SINCRO/
├── core/                  # Formulação matemática e componentes do modelo
├── sistema/               # Cadastros, restrições, parâmetros e cortes da FCF
├── Dados de Entrada/      # Séries temporais e condições iniciais
├── Saidas/                # Resultados e logs do estudo
├── assets/                # Identidade visual do projeto
├── config.json            # Configuração do estudo
├── main.py                # Ponto de entrada
├── modos_execucao.py      # Estratégias de resolução
├── read_data.py           # Leitura de dados e geração de relatórios
└── terminal.py            # Apresentação no terminal
```

Os principais dados de entrada incluem demanda, geração renovável, vazões incrementais, defluências históricas, condições iniciais das UHEs e UTEs, modificações cadastrais e limites das restrições. A FCF deve corresponder ao instante de acoplamento ao final do horizonte de estudo.

## Resultados

Os resultados são gravados na pasta `Saidas/` (ou `Saidas/validacao/`, no modo de validação).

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

## Roadmap

- [x] Núcleo de despacho hidrotérmico individualizado e horário.
- [x] Representação da FPHA, FCF e sistemas de armazenamento.
- [x] Diagnóstico de inviabilidades e resolução em etapas.
- [ ] Consolidação da consistência cadastral, das restrições e da qualidade numérica.
- [ ] Validação comparativa com os modelos oficiais e os dados de operação.
- [ ] Automação da importação de decks DESSEM, incluindo cortes e restrições.
- [ ] Empacotamento Python e interface de linha de comando (CLI).
- [ ] Documentação técnica, testes automatizados e distribuição versionada.
- [ ] Integração entre GitHub Releases e PyPI para publicação da primeira versão estável.

## Pesquisa e colaboração

O SINCRO é um projeto de pesquisa em desenvolvimento. Sugestões, discussões metodológicas e relatos de inconsistências são bem-vindos por meio dos recursos de colaboração do [repositório](https://github.com/Abonvicine/SINCRO), conforme as permissões de acesso concedidas.

A referência bibliográfica definitiva, as condições de distribuição e a licença do software serão consolidadas antes da publicação oficial. A disponibilização deste README não constitui concessão de licença de uso do código ou da identidade visual.

---

<p align="center">
  <img src="assets/sincro-icon.png" alt="Símbolo SINCRO" width="64"><br>
  <strong>SINCRO</strong><br>
  Simulador Individualizado e Cronológico da Operação
</p>
