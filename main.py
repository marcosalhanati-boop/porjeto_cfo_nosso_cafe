import os
import requests
import psycopg2
import holidays
import smtplib
import calendar
import matplotlib.pyplot as plt
import pandas as pd
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.image import MIMEImage
from dotenv import load_dotenv
from db_conn import conectar

# Novo SDK oficial do Google
import google.genai as genai

load_dotenv()

# Configurações
SAIPOS_TOKEN = os.getenv("SAIPOS_TOKEN")
DB_URL = os.getenv("SUPABASE_DB_URL")
GEMINI_KEY = os.getenv("GEMINI_API_KEY")
GMAIL_USER = os.getenv("GMAIL_USER")
GMAIL_APP_PWD = os.getenv("GMAIL_APP_PWD")
DESTINATARIOS_RAW = os.getenv("DESTINATARIO", "")

def extrair_forma_pagamento(venda):
    pagamentos = venda.get('payments', [])
    if not pagamentos:
        return "Não Informado"
    return pagamentos[0].get('payment_method_name', 'Outros')

def enviar_email_html_com_grafico(assunto, corpo_html, caminho_foto):
    if not DESTINATARIOS_RAW: return
    lista_emails = [e.strip() for e in DESTINATARIOS_RAW.split(',')]

    msg = MIMEMultipart('related')
    msg['From'] = GMAIL_USER
    msg['To'] = ", ".join(lista_emails)
    msg['Subject'] = assunto

    msg_html = MIMEText(corpo_html, 'html', 'utf-8')
    msg.attach(msg_html)

    if caminho_foto and os.path.exists(caminho_foto):
        with open(caminho_foto, 'rb') as f:
            img = MIMEImage(f.read())
            img.add_header('Content-ID', '<grafico>')
            img.add_header('Content-Disposition', 'inline', filename=caminho_foto)
            msg.attach(img)

    try:
        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(GMAIL_USER, GMAIL_APP_PWD)
            server.send_message(msg)
            print("E-mail com gráfico enviado com sucesso!")
    except Exception as e:
        print(f"Erro e-mail: {e}")

def obter_comparativo_mtd_texto(cursor):
    ontem = datetime.now() - timedelta(days=1)
    dia_fechamento = ontem.day

    inicio_atual = ontem.replace(day=1).strftime('%Y-%m-%d')
    fim_atual = ontem.strftime('%Y-%m-%d')

    mes_anterior_dt = (ontem.replace(day=1) - timedelta(days=1))
    ultimo_dia_mes_ant = calendar.monthrange(mes_anterior_dt.year, mes_anterior_dt.month)[1]
    dia_fim_ant = min(dia_fechamento, ultimo_dia_mes_ant)

    inicio_ant = mes_anterior_dt.replace(day=1).strftime('%Y-%m-%d')
    fim_ant = mes_anterior_dt.replace(day=dia_fim_ant).strftime('%Y-%m-%d')

    mes_retrasado_dt = (mes_anterior_dt.replace(day=1) - timedelta(days=1))
    ultimo_dia_mes_retr = calendar.monthrange(mes_retrasado_dt.year, mes_retrasado_dt.month)[1]
    dia_fim_retr = min(dia_fechamento, ultimo_dia_mes_retr)

    inicio_retr = mes_retrasado_dt.replace(day=1).strftime('%Y-%m-%d')
    fim_retr = mes_retrasado_dt.replace(day=dia_fim_retr).strftime('%Y-%m-%d')

    def buscar_total(ini, fim):
        cursor.execute("SELECT SUM(valor_total) FROM vendas WHERE data_venda >= %s AND data_venda <= %s", (ini, fim))
        res = cursor.fetchone()[0]
        return float(res) if res else 0.0

    t_atual = buscar_total(inicio_atual, fim_atual)
    t_ant = buscar_total(inicio_ant, fim_ant)
    t_retr = buscar_total(inicio_retr, fim_retr)

    def calc_var(atual, base):
        return ((atual - base) / base * 100) if base > 0 else 0

    v_ant = calc_var(t_atual, t_ant)
    v_retr = calc_var(t_atual, t_retr)

    texto = f"📈 COMPARATIVO MTD (Acumulado até dia {dia_fechamento})\n"
    texto += f"------------------------------------------\n"
    texto += f"ESTE MÊS ({ontem.strftime('%b/%y')}): R$ {t_atual:,.2f}\n"
    texto += f"MÊS ANTERIOR ({mes_anterior_dt.strftime('%b/%y')}): R$ {t_ant:,.2f} ({v_ant:+.1f}% {'🟢 ↑' if v_ant >=0 else '🔴 ↓'})\n"
    texto += f"MÊS RETRASADO ({mes_retrasado_dt.strftime('%b/%y')}): R$ {t_retr:,.2f} ({v_retr:+.1f}% {'🟢 ↑' if v_retr >=0 else '🔴 ↓'})\n"
    texto += f"------------------------------------------\n"
    return texto

def gerar_grafico_acumulado(cursor, ontem_dt):
    """ Busca faturamento dia a dia e plota a curva acumulada com Meta Fixa de 60k """
    inicio_atual = ontem_dt.replace(day=1).strftime('%Y-%m-%d')
    fim_atual = ontem_dt.strftime('%Y-%m-%d')

    mes_anterior_dt = (ontem_dt.replace(day=1) - timedelta(days=1))
    inicio_ant = mes_anterior_dt.replace(day=1).strftime('%Y-%m-%d')
    ultimo_dia_ant = calendar.monthrange(mes_anterior_dt.year, mes_anterior_dt.month)[1]
    fim_ant = mes_anterior_dt.replace(day=ultimo_dia_ant).strftime('%Y-%m-%d')

    mes_retrasado_dt = (mes_anterior_dt.replace(day=1) - timedelta(days=1))
    inicio_retr = mes_retrasado_dt.replace(day=1).strftime('%Y-%m-%d')
    ultimo_dia_retr = calendar.monthrange(mes_retrasado_dt.year, mes_retrasado_dt.month)[1]
    fim_retr = mes_retrasado_dt.replace(day=ultimo_dia_retr).strftime('%Y-%m-%d')

    # Queries de faturamento
    cursor.execute("""
        SELECT extract(day from data_venda)::int as dia, SUM(valor_total) as total
        FROM vendas WHERE data_venda >= %s AND data_venda <= %s
        GROUP BY dia ORDER BY dia
    """, (inicio_atual, fim_atual))
    vendas_atual = {r[0]: float(r[1]) for r in cursor.fetchall()}

    cursor.execute("""
        SELECT extract(day from data_venda)::int as dia, SUM(valor_total) as total
        FROM vendas WHERE data_venda >= %s AND data_venda <= %s
        GROUP BY dia ORDER BY dia
    """, (inicio_ant, fim_ant))
    vendas_anterior = {r[0]: float(r[1]) for r in cursor.fetchall()}

    cursor.execute("""
        SELECT extract(day from data_venda)::int as dia, SUM(valor_total) as total
        FROM vendas WHERE data_venda >= %s AND data_venda <= %s
        GROUP BY dia ORDER BY dia
    """, (inicio_retr, fim_retr))
    vendas_retrasado = {r[0]: float(r[1]) for r in cursor.fetchall()}

    # Alinha os dados em um DataFrame
    dias_mes = list(range(1, 32))
    df = pd.DataFrame(index=dias_mes)
    df['Atual'] = df.index.map(vendas_atual).fillna(0.0)
    df['Anterior'] = df.index.map(vendas_anterior).fillna(0.0)
    df['Retrasado'] = df.index.map(vendas_retrasado).fillna(0.0)

    # Cálculo da Meta Fixa de 60.000 distribuída pelos dias do mês atual
    dias_no_mes_atual = calendar.monthrange(ontem_dt.year, ontem_dt.month)[1]
    meta_diaria_proporcional = 60000.0 / dias_no_mes_atual
    df['Acumulado_Meta'] = df.index * meta_diaria_proporcional
    
    # Oculta valores da meta para dias além do fim do mês (ex: dia 31 em meses de 30 dias)
    df.loc[df.index > dias_no_mes_atual, 'Acumulado_Meta'] = None

    # Somatório acumulado dos valores reais
    df['Acumulado_Atual'] = df['Atual'].cumsum()
    df['Acumulado_Anterior'] = df['Anterior'].cumsum()
    df['Acumulado_Retrasado'] = df['Retrasado'].cumsum()

    # Oculta dias futuros do mês atual
    df.loc[df.index > ontem_dt.day, 'Acumulado_Atual'] = None

    # Plotagem
    plt.figure(figsize=(10, 5))

    plt.plot(df.index, df['Acumulado_Retrasado'], label=f'Retrasado ({mes_retrasado_dt.strftime("%b/%y")})', color='#3498db', linestyle='-.', marker='^', markersize=4, alpha=0.7)
    plt.plot(df.index, df['Acumulado_Anterior'], label=f'Anterior ({mes_anterior_dt.strftime("%b/%y")})', color='#9b59b6', linestyle=':', marker='s', markersize=4, alpha=0.7)
    
    # Linha da Meta Fixa (R$ 60k)
    plt.plot(df.index, df['Acumulado_Meta'], label='Meta Fixa (R$ 60.000)', color='#e74c3c', linestyle='--', linewidth=2)
    
    # Linha do Executado Atual
    plt.plot(df.index, df['Acumulado_Atual'], label=f'Mês Atual ({ontem_dt.strftime("%b/%y")})', color='#27ae60', linewidth=2.5, marker='o')

    plt.title('Evolução do Faturamento Acumulado vs Meta Fixa - Nosso Café', fontsize=14, fontweight='bold', pad=15)
    plt.xlabel('Dia do Mês', fontsize=11)
    plt.ylabel('Acumulado (R$)', fontsize=11)
    plt.grid(True, linestyle=':', alpha=0.6)
    plt.legend(loc='upper left', fontsize=10)
    plt.xticks(range(1, 32, 2))

    plt.tight_layout()
    caminho_grafico = 'acumulado_cfo.png'
    plt.savefig(caminho_grafico, dpi=150)
    plt.close()
    return caminho_grafico

def calcular_meta_dinamica(cursor, data_analise):
    br_holidays = holidays.Brazil()
    is_feriado_fds = data_analise.weekday() >= 5 or data_analise in br_holidays
    dia_semana = data_analise.weekday()

    query = """
        SELECT AVG(total_dia) FROM (
            SELECT data_venda::date, SUM(valor_total) as total_dia
            FROM vendas
            WHERE data_venda::date < %s 
            AND data_venda::date >= %s - INTERVAL '90 days'
            AND extract(dow from data_venda) = %s
            GROUP BY data_venda::date
        ) as historico
    """
    cursor.execute(query, (data_analise, data_analise, dia_semana))
    resultado = cursor.fetchone()[0]

    media_historica = float(resultado) if resultado else (1800.0 if is_feriado_fds else 1200.0)
    return round(media_historica * 1.025, 2)

def job_completo():
    ontem_dt = datetime.now() - timedelta(days=1)
    ontem_str = ontem_dt.strftime("%Y-%m-%d")
    dia_semana_pt = {0: "Segunda", 1: "Terça", 2: "Quarta", 3: "Quinta", 4: "Sexta", 5: "Sábado", 6: "Domingo"}
    nome_dia = dia_semana_pt[ontem_dt.weekday()]
    print(f"--- Iniciando Processamento: {ontem_str} ({nome_dia}) ---")

    # Sync Saipos -> Supabase
    # Sincroniza os últimos 3 dias (não só ontem): se a carga falhar um dia,
    # o próximo dia recupera sozinho. O upsert por id_venda evita duplicidade.
    url = "https://data.saipos.io/v1/search_sales_v3"
    headers = {"Authorization": f"Bearer {SAIPOS_TOKEN}", "Accept": "application/json"}

    conn = conectar()
    with conn.cursor() as cur:
        for delta in (2, 1, 0):
            dia_sync = (datetime.now() - timedelta(days=delta + 1)).strftime("%Y-%m-%d")
            params = {
                "p_date_column_filter": "shift_date",
                "p_filter_date_start": f"{dia_sync}T00:00:00",
                "p_filter_date_end": f"{dia_sync}T23:59:59"
            }
            r = requests.get(url, headers=headers, params=params, timeout=60)
            if r.status_code != 200:
                print(f"Saipos retornou {r.status_code} para {dia_sync}; dia não sincronizado.")
                continue
            vendas = r.json()
            for v in vendas:
                if v.get('canceled') == 'Y': continue
                forma = extrair_forma_pagamento(v)
                # data_venda (date) segue como antes; data_hora_venda guarda o horário real
                # da venda, usado na análise por turno (manhã / almoço / tarde).
                cur.execute("""
                    INSERT INTO vendas (id_venda, data_venda, data_hora_venda, valor_total, forma_pagamento)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (id_venda) DO UPDATE SET
                        data_hora_venda = EXCLUDED.data_hora_venda,
                        valor_total = EXCLUDED.valor_total,
                        forma_pagamento = EXCLUDED.forma_pagamento;
                """, (v.get('id_sale'), v.get('created_at'), v.get('created_at'), v.get('total_amount'), forma))
            conn.commit()
            print(f"{dia_sync}: {len(vendas)} vendas sincronizadas.")

    # Cálculo de Métricas
    cur = conn.cursor()
    meta_hoje = calcular_meta_dinamica(cur, ontem_dt.date())

    cur.execute("SELECT SUM(valor_total) FROM vendas WHERE data_venda::date = %s", (ontem_str,))
    venda_dia = float(cur.fetchone()[0] or 0)

    cur.execute("SELECT SUM(valor_total) FROM vendas WHERE date_trunc('month', data_venda) = date_trunc('month', %s::date)", (ontem_str,))
    acumulado_mes = float(cur.fetchone()[0] or 0)

    # Meta Mensal Fixa de R$ 60.000,00
    meta_mensal_cfo = 60000.0
    percentual_atingido_meta = (acumulado_mes / meta_mensal_cfo * 100) if meta_mensal_cfo > 0 else 0.0

    cur.execute("SELECT SUM(valor_total) FROM vendas WHERE date_trunc('year', data_venda) = date_trunc('year', %s::date)", (ontem_str,))
    acumulado_ano = float(cur.fetchone()[0] or 0)

    dia_atual = ontem_dt.day
    media_diaria_mes = acumulado_mes / dia_atual
    ultimo_dia = calendar.monthrange(ontem_dt.year, ontem_dt.month)[1]
    projecao_final = media_diaria_mes * ultimo_dia

    bloco_comparativo_texto = obter_comparativo_mtd_texto(cur)
    caminho_grafico = gerar_grafico_acumulado(cur, ontem_dt)

    # Prompt da IA
    texto_prompt = f"""
    Aja como Diretor financeiro do 'Nosso Café'. O relatório é para as gestoras Marcela e Natali.
    Analise os resultados de {ontem_str} ({nome_dia}):

    - VENDA REAL DO DIA: R${venda_dia:.2f}
    - META DIÁRIA CALCULADA (Média Histórica + 2.5%): R${meta_hoje:.2f}
    - PERFORMANCE DO DIA: {'✅ ACIMA DA META' if venda_dia >= meta_hoje else '❌ ABAIXO DA META'}
    - SUPERÁVIT/DÉFICIT DIÁRIO: R${venda_dia - meta_hoje:.2f}

    - ACUMULADO MÊS ATUAL: R${acumulado_mes:.2f}
    - META MENSAL FIXA CFO: R${meta_mensal_cfo:.2f}
    - % DA META MENSAL ATINGIDO ATÉ AGORA: {percentual_atingido_meta:.1f}%

    - ACUMULADO ANO: R${acumulado_ano:.2f}
    - PROJEÇÃO FINAL DO MÊS: R${projecao_final:.2f}
    - COMPARATIVO DE PERÍODOS ANTERIORES (MTD):
    {bloco_comparativo_texto}

    Diretrizes:
    1. Foque em análise financeira e estratégica em relação à meta de R$ 60.000,00.
    2. Avalie se o ritmo atual (% da meta mensal atingido e projeção) é suficiente para alcançar os R$ 60 mil.
    3. Destaque o crescimento anual.
    4. Seja direto, executivo e profissional.
    """

    # Execução da IA
    relatorio_ia = ""
    try:
        client = genai.Client(api_key=GEMINI_KEY.strip())
        modelos_disponiveis = [m.name for m in client.models.list()]
        preferencia = ['gemini-2.0-flash', 'gemini-1.5-flash']

        fila_tentativa = []
        for p in preferencia:
            for m in modelos_disponiveis:
                if p in m and m not in fila_tentativa: fila_tentativa.append(m)
        for m in modelos_disponiveis:
            if m not in fila_tentativa: fila_tentativa.append(m)

        for modelo_teste in fila_tentativa:
            try:
                print(f"Tentando: {modelo_teste}...")
                response = client.models.generate_content(model=modelo_teste, contents=texto_prompt)
                if response and response.text:
                    relatorio_ia = response.text
                    print(f"Sucesso absoluto com: {modelo_teste}!")
                    break
            except Exception as e_mod:
                print(f"Modelo {modelo_teste} recusou: {e_mod}")
                continue
    except Exception as e_critico:
        print(f"Erro ao acessar API do Google: {e_critico}")

    if not relatorio_ia:
        relatorio_ia = "O sistema de análise estratégica automática da IA está indisponível temporariamente, mas os dados abaixo foram calculados com sucesso."

    # Montagem do HTML
    bloco_comparativo_html = bloco_comparativo_texto.replace('\n', '<br>')
    relatorio_ia_html = relatorio_ia.replace('\n', '<br>')

    corpo_html = f"""
    <html>
    <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6; max-width: 650px; margin: 0 auto; padding: 20px;">
        <h2 style="color: #6F4E37; border-bottom: 2px solid #6F4E37; padding-bottom: 5px;">☕ RELATÓRIO FINANCEIRO DIÁRIO - NOSSO CAFÉ</h2>
        <p><strong>Competência:</strong> {ontem_str} ({nome_dia})</p>

        <div style="background-color: #fcfcfc; padding: 15px; border-radius: 5px; border-left: 5px solid #6F4E37; box-shadow: 0 1px 3px rgba(0,0,0,0.05); margin-bottom: 20px;">
            <span style="font-size: 15px;">{bloco_comparativo_html}</span>
            <hr style="border: 0; border-top: 1px solid #eee; margin: 12px 0;">
            <strong>🎯 META MENSAL FIXA:</strong> R$ {meta_mensal_cfo:,.2f}<br>
            <strong>📊 DESEMPENHO DA META MENSAL:</strong> <span style="color: {'#27ae60' if percentual_atingido_meta >= 100 else '#d35400'}; font-weight: bold;">{percentual_atingido_meta:.1f}% atingidos</span><br>
            <strong>📅 ACUMULADO NO ANO (YTD):</strong> R$ {acumulado_ano:,.2f}
        </div>

        <h3 style="color: #2c3e50; margin-top: 25px; margin-bottom: 10px;">📈 EVOLUÇÃO ACUMULADA DIA A DIA</h3>
        <p style="font-size: 13px; color: #7f8c8d; margin-bottom: 15px;">A linha tracejada vermelha representa a meta linear de R$ 60.000,00. A linha verde reflete o real executado no mês.</p>

        <div style="text-align: center; margin-bottom: 25px;">
            <img src="cid:grafico" alt="Gráfico de Evolução de Vendas" style="max-width: 100%; height: auto; border: 1px solid #eaeded; border-radius: 6px; box-shadow: 0 2px 5px rgba(0,0,0,0.05);"/>
        </div>

        <h3 style="color: #6F4E37; margin-top: 25px; margin-bottom: 10px;">📊 ANÁLISE ESTRATÉGICA DO CFO</h3>
        <div style="background-color: #fdf6f0; padding: 18px; border-radius: 6px; font-style: italic; border: 1px solid #f5e6da; color: #4a3728;">
            {relatorio_ia_html}
        </div>

        <hr style="border: 0; border-top: 1px solid #eee; margin-top: 35px;">
        <p style="font-size: 11px; color: #999; text-align: center;">Gerado automaticamente pelo ecossistema de dados do Nosso Café.</p>
    </body>
    </html>
    """

    enviar_email_html_com_grafico(f"Relatório Diário Nosso Café - {ontem_str}", corpo_html, caminho_grafico)

    if os.path.exists(caminho_grafico):
        os.remove(caminho_grafico)

    cur.close()
    conn.close()

if __name__ == "__main__":
    job_completo()
