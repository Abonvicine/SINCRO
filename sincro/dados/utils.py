import pandas as pd

from sincro import DECK_PADRAO


def apply_modifs(uhe_dict,modifs,save_file = False, filepath=DECK_PADRAO / "saidas" / "uhe_modif.xlsx"):
    for m in modifs:
        uhe_dict[m["COD"]][m["PARAM"]] = m["VALOR"]
    if save_file:
        df = pd.DataFrame(uhe_dict,)
        df.to_excel(filepath, sheet_name="UHE")
    return uhe_dict

def draw_upstreams(uhe_dict, usinas_simuladas, filepath, *, montantes=None):
    """Escreve um caminho por cabeceira, na ordem de escoamento."""
    simuladas = set(usinas_simuladas)
    if montantes is None:
        montantes = upstream(uhe_dict, simuladas)
    # O mesmo mapa alimenta upstreams.txt. Uma usina separada de sua montante
    # por uma UHE fora da simulação também pertence à cascata dessa montante.
    representadas = set()
    caminhos = []
    for i, origem in enumerate(sorted(simuladas - montantes.keys()), start=1):
        caminho = []
        visitadas = set()
        atual = origem
        while atual in uhe_dict:
            if atual in visitadas:
                raise ValueError(f"Ciclo na cascata da UHE {origem}, passando por {atual}")
            visitadas.add(atual)
            if atual in simuladas:
                representadas.add(atual)
                nome = uhe_dict[atual].get("NOME", str(atual))
                caminho.append(f"{nome} ({atual})")
            atual = uhe_dict[atual]["JUSANTE"]
        caminhos.append(f"{i}:\n" + " > ".join(caminho) + "\n\n")
    # Um ciclo isolado pode não ter cabeceira de onde iniciar o percurso.
    if simuladas - representadas:
        raise ValueError(f"UHEs sem caminho a partir de uma cabeceira: {sorted(simuladas - representadas)}")
    with open(filepath, "w", encoding="utf-8") as arquivo:
        arquivo.writelines(caminhos)


def upstream(uhe_dict, usinas_simuladas):
    """
    Gera um dicionário de usinas de montante a partir do mapa de jusante,
    considerando apenas as usinas simuladas e ignorando as não simuladas.

    Parâmetros:
    -----------
    uhe_dict : dict
        Dicionário completo das usinas (mesmo formato da função anterior).
    usinas_simuladas : list or set
        Lista ou conjunto com os códigos das usinas simuladas.

    Retorna:
    --------
    dict
        Dicionário no formato {usina_jusante: [lista_de_usinas_montante_simuladas]}
        onde cada chave é uma usina simulada e os valores são as usinas simuladas
        que vertem diretamente nela (após pular as não simuladas).
    """
    sim_set = set(usinas_simuladas)
    jusante = {cod: dados['JUSANTE'] for cod, dados in uhe_dict.items()}

    # Mapa de afluentes diretos (todas as usinas, simuladas ou não)
    upstream_all = {}
    for cod, jus in jusante.items():
        if jus not in (0, None):
            upstream_all.setdefault(jus, []).append(cod)

    # Para cada usina simulada, queremos as usinas simuladas que estão imediatamente
    # a montante dela na cascata (pulando as não simuladas).
    # Isso é equivalente a: para cada usina simulada, procurar em seus afluentes diretos;
    # se o afluente for simulado, adiciona; se não for, busca recursivamente nos afluentes
    # desse afluente até encontrar simuladas.
    montante = {}
    for u in sim_set:
        ups = []
        pilha = list(upstream_all.get(u, []))
        while pilha:
            cand = pilha.pop()
            if cand in sim_set:
                ups.append(cand)
            else:
                # adiciona os afluentes de cand (que podem conter simuladas)
                pilha.extend(upstream_all.get(cand, []))
        if ups:
            montante[u] = sorted(ups)   # ordenado para consistência

    return montante


def write_upstream_txt(montante_dict, filepath):
    """
    Salva o dicionário de montante em um arquivo de texto.

    Parâmetros:
    -----------
    montante_dict : dict
        Dicionário no formato {usina: [lista_de_montante]}
    filepath : str
        Caminho para salvar o arquivo.
    """
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write("Dicionário de usinas de montante (apenas simuladas):\n")
        f.write("Chave (usina) -> Lista de afluentes simulados\n\n")
        for u in sorted(montante_dict.keys()):
            f.write(f"{u}: {montante_dict[u]}\n")
