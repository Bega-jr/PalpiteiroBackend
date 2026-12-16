import os
import time
from datetime import datetime

import requests
from supabase import create_client

CAIXA = 'https://servicebus2.caixa.gov.br/portaldeloterias/api/lotofacil'
ALTERNATIVA = 'https://loteriascaixa-api.herokuapp.com/api/lotofacil'
TABELA = 'lotofacil_concursos'
HEADERS = {'User-Agent': 'PalpiteiroBackend/19.3', 'Accept': 'application/json'}
TIMEOUT = 25


def obter_json(url):
    for tentativa in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
            print(f'GET {url} -> HTTP {r.status_code}', flush=True)
            if r.status_code in (403, 401, 404):
                raise RuntimeError(f'HTTP {r.status_code} em {url}')
            if r.status_code in (429, 500, 502, 503, 504) and tentativa < 2:
                time.sleep(3 * (tentativa + 1))
                continue
            r.raise_for_status()
            return r.json()
        except (requests.Timeout, requests.ConnectionError):
            if tentativa == 2:
                raise
            time.sleep(3 * (tentativa + 1))
    raise RuntimeError(f'API indisponível: {url}')


def converter_alternativa(d):
    if not isinstance(d, dict):
        raise ValueError('Resposta alternativa não é um objeto JSON')
    # Exigir campos essenciais. Não preencher dados financeiros ausentes com zeros.
    obrigatorios = ('concurso', 'data', 'dezenas', 'premiacoes',
                    'valorArrecadado', 'estimativaPremio', 'localGanhadores', 'acumulou')
    ausentes = [k for k in obrigatorios if k not in d or d[k] is None]
    if ausentes:
        raise ValueError(f'API alternativa incompleta: {ausentes}')
    rateios = []
    for item in d['premiacoes']:
        if not all(k in item and item[k] is not None for k in ('faixa', 'ganhadores', 'valorPremio')):
            raise ValueError('Premiação alternativa incompleta')
        rateios.append({'faixa': int(item['faixa']),
                        'numeroDeGanhadores': item['ganhadores'],
                        'valorPremio': item['valorPremio']})
    return {'numero': d['concurso'], 'dataApuracao': d['data'],
            'listaDezenas': d['dezenas'], 'listaRateioPremio': rateios,
            'valorArrecadado': d['valorArrecadado'],
            'acumulado': d['acumulou'],
            'valorEstimadoProximoConcurso': d['estimativaPremio'],
            'listaMunicipioUFGanhadores': d['localGanhadores']}


def validar(d, numero=None):
    if not isinstance(d, dict):
        raise ValueError('JSON inválido')
    n = int(d['numero'])
    if n < 1 or (numero is not None and n != numero):
        raise ValueError(f'Concurso incorreto: {n}, esperado {numero}')
    data = datetime.strptime(d['dataApuracao'], '%d/%m/%Y').date()
    if data > datetime.now().date():
        raise ValueError('Data do sorteio está no futuro')
    dezenas = [int(x) for x in d['listaDezenas']]
    if len(dezenas) != 15 or len(set(dezenas)) != 15 or any(x < 1 or x > 25 for x in dezenas):
        raise ValueError(f'Dezenas inválidas no concurso {n}')
    rateios = d['listaRateioPremio']
    if not isinstance(rateios, list) or {int(x['faixa']) for x in rateios} != set(range(1, 6)):
        raise ValueError(f'Rateio incompleto no concurso {n}')
    for x in rateios:
        if x.get('numeroDeGanhadores') is None or x.get('valorPremio') is None:
            raise ValueError(f'Rateio sem valores no concurso {n}')
    for campo in ('valorArrecadado', 'acumulado', 'valorEstimadoProximoConcurso', 'listaMunicipioUFGanhadores'):
        if campo not in d or d[campo] is None:
            raise ValueError(f'Campo obrigatório ausente: {campo}')
    if not isinstance(d['listaMunicipioUFGanhadores'], list):
        raise ValueError('Municípios inválidos')
    return d


def buscar(numero=None):
    fontes = [
        ('Caixa', CAIXA if numero is None else f'{CAIXA}/{numero}', lambda x: x),
        ('Alternativa', f'{ALTERNATIVA}/latest' if numero is None else f'{ALTERNATIVA}/{numero}', converter_alternativa),
    ]
    erros = []
    for nome, url, conversor in fontes:
        try:
            dados = validar(conversor(obter_json(url)), numero)
            print(f'Fonte aprovada: {nome}, concurso {dados["numero"]}', flush=True)
            return dados
        except (requests.RequestException, RuntimeError, ValueError, KeyError, TypeError) as exc:
            erros.append(f'{nome}: {exc}')
            print(f'Fonte rejeitada: {nome}: {exc}', flush=True)
    raise RuntimeError('Nenhuma fonte confiável disponível: ' + ' | '.join(erros))


def normalizar(d):
    dezenas = sorted(int(x) for x in d['listaDezenas'])
    rateios = {int(x['faixa']): x for x in d['listaRateioPremio']}
    registro = {
        'concurso': int(d['numero']),
        'data': datetime.strptime(d['dataApuracao'], '%d/%m/%Y').strftime('%Y-%m-%d'),
        'dezenas': dezenas,
        'soma': sum(dezenas),
        'pares': sum(x % 2 == 0 for x in dezenas),
        'impares': sum(x % 2 != 0 for x in dezenas),
        'arrecadacao': d['valorArrecadado'],
        'acumulado': d['acumulado'],
        'estimativa_proximo': d['valorEstimadoProximoConcurso'],
        'municipios': d['listaMunicipioUFGanhadores'],
    }
    for faixa, acertos in enumerate((15, 14, 13, 12, 11), start=1):
        registro[f'ganhadores_{acertos}'] = rateios[faixa]['numeroDeGanhadores']
        registro[f'valor_{acertos}'] = rateios[faixa]['valorPremio']
    return registro


def main():
    url = os.getenv('SUPABASE_URL', '').strip()
    key = os.getenv('SUPABASE_KEY', '').strip()
    if not url or not key:
        raise RuntimeError('SUPABASE_URL e SUPABASE_KEY são obrigatórios')
    db = create_client(url, key)
    resposta = db.table(TABELA).select('concurso').order('concurso', desc=True).limit(1).execute()
    ultimo_db = int(resposta.data[0]['concurso']) if resposta.data else 0
    print(f'Último concurso Supabase: {ultimo_db}', flush=True)
    atual = buscar()
    ultimo_api = int(atual['numero'])
    if ultimo_api < ultimo_db:
        raise RuntimeError(f'Fonte atrasada: {ultimo_api} < {ultimo_db}')
    if ultimo_api == ultimo_db:
        print('Nenhum concurso novo')
        return
    pendentes = []
    for n in range(ultimo_db + 1, ultimo_api + 1):
        dados = atual if n == ultimo_api else buscar(n)
        pendentes.append(normalizar(dados))
    # Só grava após validar todos os concursos pendentes.
    for i in range(0, len(pendentes), 50):
        lote = pendentes[i:i + 50]
        db.table(TABELA).upsert(lote, on_conflict='concurso').execute()
        print(f'Gravados concursos {lote[0]["concurso"]} a {lote[-1]["concurso"]}', flush=True)
    print(f'Atualização concluída: {len(pendentes)} concursos', flush=True)


if __name__ == '__main__':
    main()
