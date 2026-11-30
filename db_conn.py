"""Conexão com o Supabase.

Se existir o Secret SUPABASE_DB_PASSWORD, a senha é lida dele (aceita qualquer
caractere especial, sem precisar converter para %40, %23 etc.) e o restante
(usuário, servidor, porta, banco) vem de SUPABASE_DB_URL, que fica SEM senha:
postgresql://postgres.jrswcsqalncudnzddfli@aws-1-sa-east-1.pooler.supabase.com:5432/postgres
Sem SUPABASE_DB_PASSWORD, usa SUPABASE_DB_URL completa, como antes.
"""
import os
from urllib.parse import unquote, urlsplit

import psycopg2


def conectar():
    url = (os.getenv("SUPABASE_DB_URL") or "").strip()
    senha = os.getenv("SUPABASE_DB_PASSWORD")
    if not senha:
        return psycopg2.connect(url)
    u = urlsplit(url)
    return psycopg2.connect(
        host=u.hostname,
        port=u.port or 5432,
        dbname=u.path.lstrip("/") or "postgres",
        user=unquote(u.username or "postgres"),
        password=senha.strip("\r\n"),
    )
