import os
import pandas as pd

def apply_modifs(uhe_dict,modifs,save_file = False, filepath="./Saidas/uhe_modif.xlsx"):
    for m in modifs:
        uhe_dict[m["COD"]][m["PARAM"]] = m["VALOR"]
    if save_file:
        df = pd.DataFrame(uhe_dict,)
        df.to_excel(filepath, sheet_name="UHE")
    return uhe_dict

def draw_upstreams(uhe_dict, usinas_simuladas, filepath):

    """
    Escreve um arquivo de texto com as cascatas hidráulicas considerando apenas
    as usinas que serão simuladas. As usinas não simuladas são ignoradas,
    conectando diretamente as simuladas a montante com as simuladas a jusante.

    Parâmetros:
    -----------
    uhe_dict : dict
        Dicionário com todas as usinas (simuladas ou não) no formato
        {cod: {"NOME": nome, "JUSANTE": cod_jusante}}.
        JUSANTE pode ser 0, None, ou um código inteiro.
    usinas_simuladas : list or set
        Lista ou conjunto com os códigos das usinas que serão simuladas.
    filepath : str
        Caminho completo para salvar o arquivo .txt.
    """
    # Converter usinas_simuladas para set para busca rápida
    sim_set = set(usinas_simuladas)

    # Construir dicionário de jusante para todas
    jusante = {cod: dados['JUSANTE'] for cod, dados in uhe_dict.items()}

    # Identificar as cabeceiras simuladas:
    # São usinas simuladas que NÃO têm nenhuma usina simulada a montante.
    # Ou seja, a usina que está imediatamente a montante (se existir) não é simulada,
    # ou não há usina a montante.
    cabeceras = []
    for cod in sim_set:
        # Encontrar todas as usinas que têm este código como jusante (ou seja, que vertem para cod)
        # Precisamos do mapa reverso: de cada usina, quem são seus afluentes.
        # Vamos construir um dicionário de upstream (quem verte para quem)
        upstream = {}
        for c, j in jusante.items():
            if j not in (0, None):
                upstream.setdefault(j, []).append(c)

        # Verificar se algum afluente de cod está no conjunto de simuladas
        afluentes = upstream.get(cod, [])
        if not any(a in sim_set for a in afluentes):
            cabeceras.append(cod)

    # Ordenar cabeceiras para consistência
    cabeceras.sort()

    # Construir caminhos a partir de cada cabeceira simulada
    caminhos = []
    for cab in cabeceras:
        caminho = []
        atual = cab
        while atual is not None and atual != 0 and atual in uhe_dict:
            # Se a usina atual for simulada, adiciona ao caminho
            if atual in sim_set:
                nome = uhe_dict[atual].get('NOME', str(atual))
                caminho.append(f"{nome} ({atual})")
            # Avança para a jusante original
            atual = jusante.get(atual)
        caminhos.append(caminho)

    # Escrever arquivo
    with open(filepath, 'w', encoding='utf-8') as f:
        for i, caminho in enumerate(caminhos, start=1):
            if caminho:  # só escreve se não estiver vazio
                f.write(f"{i}:\n")
                f.write(" > ".join(caminho) + "\n\n")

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
    print(f"Arquivo de configuração hidraulica salvo em: {filepath}")
