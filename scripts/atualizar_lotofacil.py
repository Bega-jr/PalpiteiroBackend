import os
import time
import requests

from datetime import datetime
from supabase import create_client, Client


# ==================================================
# CONFIGURAÇÕES
# ==================================================

BASE_URL = (
    "https://servicebus2.caixa.gov.br"
    "/portaldeloterias/api/lotofacil"
)

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "").strip()

TABELA = "lotofacil_concursos"

TIMEOUT = 30
MAX_TENTATIVAS = 3
TAMANHO_LOTE = 50

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "pt-BR,pt;q=0.9",
    "Referer": "https://loterias.caixa.gov.br/",
}


# ==================================================
# CONEXÃO SUPABASE
# ==================================================

if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError(
        "❌ SUPABASE_URL ou SUPABASE_KEY não encontrados."
    )

supabase: Client = create_client(
    SUPABASE_URL,
    SUPABASE_KEY
)


# ==================================================
# CONSULTAR ÚLTIMO CONCURSO NO SUPABASE
# ==================================================

def ultimo_concurso_supabase():

    resposta = (
        supabase.table(TABELA)
        .select("concurso")
        .order("concurso", desc=True)
        .limit(1)
        .execute()
    )

    if resposta.data:
        return int(resposta.data[0]["concurso"])

    return 0


# ==================================================
# SALVAR CONCURSOS NO SUPABASE
# ==================================================

def salvar_supabase(registros):

    if not registros:
        print("📭 Nenhum registro para salvar.")
        return

    total = len(registros)

    for inicio in range(0, total, TAMANHO_LOTE):

        lote = registros[
            inicio:inicio + TAMANHO_LOTE
        ]

        resposta = (
            supabase.table(TABELA)
            .upsert(
                lote,
                on_conflict="concurso"
            )
            .execute()
        )

        quantidade = (
            len(resposta.data)
            if resposta.data is not None
            else len(lote)
        )

        print(
            f"📦 Supabase: lote gravado "
            f"({quantidade} registros)"
        )


# ==================================================
# CONSULTAR API DA CAIXA
# ==================================================

def buscar_concurso(numero=None):

    url = (
        BASE_URL
        if numero is None
        else f"{BASE_URL}/{numero}"
    )

    identificador = (
        "último"
        if numero is None
        else str(numero)
    )

    for tentativa in range(1, MAX_TENTATIVAS + 1):

        try:

            print(
                f"🌐 Consultando concurso {identificador} "
                f"| Tentativa {tentativa}/{MAX_TENTATIVAS}"
            )

            resposta = requests.get(
                url,
                headers=HEADERS,
                timeout=TIMEOUT
            )

            print(
                f"📡 HTTP {resposta.status_code}"
            )

            # Bloqueio de acesso
            if resposta.status_code == 403:

                raise RuntimeError(
                    "❌ HTTP 403: acesso negado pela API "
                    "da Caixa. Possível bloqueio do "
                    "GitHub Actions."
                )

            # Erros HTTP
            resposta.raise_for_status()

            dados = resposta.json()

            # Validação básica
            if not isinstance(dados, dict):

                raise ValueError(
                    "❌ Resposta inválida da API."
                )

            if "numero" not in dados:

                raise ValueError(
                    "❌ Concurso não encontrado "
                    "na resposta da API."
                )

            if numero is not None:

                numero_recebido = int(
                    dados["numero"]
                )

                if numero_recebido != numero:

                    raise ValueError(
                        f"❌ Concurso incorreto. "
                        f"Esperado: {numero} | "
                        f"Recebido: {numero_recebido}"
                    )

            print(
                f"✅ Concurso {dados['numero']} recebido."
            )

            return dados

        except RuntimeError:
            raise

        except requests.exceptions.HTTPError as erro:

            status = erro.response.status_code

            if status not in (
                429, 500, 502, 503, 504
            ):
                raise

            print(
                f"⚠️ Erro HTTP {status}: {erro}"
            )

        except (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError
        ) as erro:

            print(
                f"⚠️ Erro de conexão: {erro}"
            )

        if tentativa < MAX_TENTATIVAS:

            espera = 5 * tentativa

            print(
                f"⏳ Aguardando {espera} segundos..."
            )

            time.sleep(espera)

    raise RuntimeError(
        f"❌ Falha ao consultar concurso "
        f"{identificador} após "
        f"{MAX_TENTATIVAS} tentativas."
    )


# ==================================================
# EXTRAIR PREMIAÇÕES
# ==================================================

def extrair_rateio(lista, faixa):

    for registro in lista or []:

        if int(registro["faixa"]) == faixa:

            return (
                registro["numeroDeGanhadores"],
                registro["valorPremio"]
            )

    return 0, 0.0


# ==================================================
# NORMALIZAR DADOS DA LOTOFÁCIL
# ==================================================

def normalizar(dados):

    dezenas = sorted(
        int(dezena)
        for dezena in dados["listaDezenas"]
    )

    # Validação das dezenas
    if (
        len(dezenas) != 15
        or len(set(dezenas)) != 15
        or any(
            dezena < 1 or dezena > 25
            for dezena in dezenas
        )
    ):

        raise ValueError(
            f"❌ Dezenas inválidas no concurso "
            f"{dados['numero']}"
        )

    rateios = dados.get(
        "listaRateioPremio", []
    )

    g15, v15 = extrair_rateio(rateios, 1)
    g14, v14 = extrair_rateio(rateios, 2)
    g13, v13 = extrair_rateio(rateios, 3)
    g12, v12 = extrair_rateio(rateios, 4)
    g11, v11 = extrair_rateio(rateios, 5)

    pares = sum(
        1 for dezena in dezenas
        if dezena % 2 == 0
    )

    impares = 15 - pares

    return {

        "concurso": int(dados["numero"]),

        "data": datetime.strptime(
            dados["dataApuracao"],
            "%d/%m/%Y"
        ).strftime("%Y-%m-%d"),

        "dezenas": dezenas,

        "soma": sum(dezenas),

        "pares": pares,

        "impares": impares,

        "arrecadacao": dados.get(
            "valorArrecadado"
        ),

        "acumulado": dados.get(
            "acumulado"
        ),

        "estimativa_proximo": dados.get(
            "valorEstimadoProximoConcurso"
        ),

        "ganhadores_15": g15,
        "valor_15": v15,

        "ganhadores_14": g14,
        "valor_14": v14,

        "ganhadores_13": g13,
        "valor_13": v13,

        "ganhadores_12": g12,
        "valor_12": v12,

        "ganhadores_11": g11,
        "valor_11": v11,

        "municipios": dados.get(
            "listaMunicipioUFGanhadores"
        ) or [],
    }


# ==================================================
# EXECUÇÃO PRINCIPAL
# ==================================================

def main():

    print("=" * 55)
    print("🚀 PALPITEIRO BACKEND")
    print("🎯 Atualização automática da Lotofácil")
    print("=" * 55)

    inicio = time.time()

    # ----------------------------------------------
    # 1. CONSULTAR SUPABASE
    # ----------------------------------------------

    ultimo_db = ultimo_concurso_supabase()

    print(
        f"📌 Último concurso no Supabase: "
        f"{ultimo_db}"
    )

    # ----------------------------------------------
    # 2. CONSULTAR CAIXA
    # ----------------------------------------------

    dados_api = buscar_concurso()

    ultimo_api = int(
        dados_api["numero"]
    )

    print(
        f"🌐 Último concurso na Caixa: "
        f"{ultimo_api}"
    )

    # ----------------------------------------------
    # 3. VERIFICAR CONCURSOS PENDENTES
    # ----------------------------------------------

    if ultimo_api <= ultimo_db:

        print(
            "✅ Banco de dados já está atualizado."
        )

        return

    total_pendentes = (
        ultimo_api - ultimo_db
    )

    print(
        f"📊 Concursos pendentes: "
        f"{total_pendentes}"
    )

    # ----------------------------------------------
    # 4. BUSCAR CONCURSOS
    # ----------------------------------------------

    novos = []

    for concurso in range(
        ultimo_db + 1,
        ultimo_api + 1
    ):

        print("-" * 45)

        print(
            f"⬇️ Processando concurso {concurso}"
        )

        # Reutiliza os dados da consulta inicial
        # quando for o último concurso
        if concurso == ultimo_api:

            dados = dados_api

        else:

            dados = buscar_concurso(
                concurso
            )

        registro = normalizar(
            dados
        )

        novos.append(
            registro
        )

        print(
            f"✅ Concurso {concurso} normalizado."
        )

    # ----------------------------------------------
    # 5. SALVAR NO SUPABASE
    # ----------------------------------------------

    if not novos:

        print(
            "📭 Nenhum concurso novo."
        )

        return

    print("=" * 55)

    print(
        f"💾 Salvando {len(novos)} "
        f"concursos no Supabase..."
    )

    salvar_supabase(
        novos
    )

    # ----------------------------------------------
    # 6. FINALIZAÇÃO
    # ----------------------------------------------

    duracao = round(
        time.time() - inicio,
        2
    )

    print("=" * 55)

    print("✅ ATUALIZAÇÃO FINALIZADA")

    print(
        f"📊 Concursos processados: "
        f"{len(novos)}"
    )

    print(
        f"⏱️ Tempo de execução: "
        f"{duracao} segundos"
    )

    print("=" * 55)


# ==================================================
# INICIAR SCRIPT
# ==================================================

if __name__ == "__main__":

    try:

        main()

    except Exception as erro:

        print("=" * 55)

        print(
            f"❌ ERRO NA ATUALIZAÇÃO: {erro}"
        )

        print("=" * 55)

        raise
