"""Recarga do histórico de vendas (jan/2026 até ontem), com o horário real da venda.

Rode UMA vez, manualmente (GitHub Actions > "Recarga historico com horario > Run workflow").
- Não apaga nada: usa upsert por id_venda.
- Recupera abril/2026 (apagado pelo reprocessar.py) e preenche data_hora_venda em todo o histórico.
"""
import os
import time
from datetime import datetime, timedelta

import psycopg2
import requests

from db_conn import conectar

SAIPOS_TOKEN = os.getenv("SAIPOS_TOKEN")
DB_URL = (os.getenv("SUPABASE_DB_URL") or "").strip()
URL = "https://data.saipos.io/v1/search_sales_v3"
INICIO = datetime(2026, 1, 1)


def forma_pagamento(venda):
    pagamentos = venda.get("payments") or []
    if not pagamentos:
        return "Não Informado"
    return pagamentos[0].get("payment_method_name", "Outros")


def buscar_dia(dia_str):
    headers = {"Authorization": f"Bearer {SAIPOS_TOKEN}", "Accept": "application/json"}
    params = {
        "p_date_column_filter": "shift_date",
        "p_filter_date_start": f"{dia_str}T00:00:00",
        "p_filter_date_end": f"{dia_str}T23:59:59",
    }
    for tentativa in range(3):
        r = requests.get(URL, headers=headers, params=params, timeout=60)
        if r.status_code == 200:
            return r.json()
        time.sleep(5 * (tentativa + 1))
    raise RuntimeError(f"Saipos retornou {r.status_code} para {dia_str}")


def diagnostico_conexao():
    """Mostra dados NÃO sensíveis da URL de conexão (nunca imprime a senha)."""
    from urllib.parse import urlsplit, unquote
    u = urlsplit(DB_URL)
    senha = unquote(u.password or "")
    print(f"[diag] usuario={u.username} host={u.hostname} porta={u.port} banco={u.path.lstrip('/')}")
    senha_env = (os.getenv("SUPABASE_DB_PASSWORD") or "").strip("\r\n")
    if senha_env:
        print(f"[diag] usando SUPABASE_DB_PASSWORD, tamanho={len(senha_env)}")
    else:
        print(f"[diag] senha na URL: tamanho={len(senha)} so_letras_numeros={senha.isalnum()}")


def main():
    diagnostico_conexao()
    fim = datetime.now() - timedelta(days=1)
    conn = conectar()
    cur = conn.cursor()
    dia, total, falhas = INICIO, 0, []
    while dia.date() <= fim.date():
        dia_str = dia.strftime("%Y-%m-%d")
        try:
            vendas = buscar_dia(dia_str)
            n = 0
            for v in vendas:
                if v.get("canceled") == "Y":
                    continue
                cur.execute(
                    """
                    INSERT INTO vendas (id_venda, data_venda, data_hora_venda, valor_total, forma_pagamento)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (id_venda) DO UPDATE SET
                        data_hora_venda = EXCLUDED.data_hora_venda,
                        valor_total = EXCLUDED.valor_total,
                        forma_pagamento = EXCLUDED.forma_pagamento;
                    """,
                    (v.get("id_sale"), v.get("created_at"), v.get("created_at"),
                     v.get("total_amount"), forma_pagamento(v)),
                )
                n += 1
            conn.commit()
            total += n
            print(f"{dia_str}: {n} vendas")
        except Exception as e:
            conn.rollback()
            falhas.append(dia_str)
            print(f"{dia_str}: ERRO {e}")
        dia += timedelta(days=1)
    print(f"Total: {total} vendas. Dias com falha: {falhas or 'nenhum'}")
    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
