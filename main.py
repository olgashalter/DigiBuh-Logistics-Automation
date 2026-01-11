import os
import base64
import re
import pdfplumber
import pandas as pd
import asyncio
import datetime
import time
from telegram import Bot
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from dotenv import load_dotenv  # Библиотека для секретных данных

# --- ЗАГРУЗКА НАСТРОЕК ИЗ .ENV ---
load_dotenv()
TELEGRAM_TOKEN = os.getenv('TELEGRAM_TOKEN')
CHAT_ID = os.getenv('CHAT_ID')
SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']


def extract_data_from_pdf(pdf_path):
    """Извлекает дату и сумму из всех страниц PDF."""
    full_text = ""
    try:
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                full_text += page.extract_text() or ""
    except Exception as e:
        return "Ошибка чтения", f"Ошибка: {e}"

    keywords = [
        r'Tasumisele kuulub', r'Arve kokku \(EUR\)', r'Tasuda kokku',
        r'Arve kokku', r'Kokku', r'Total to pay', r'Amount due'
    ]

    amount = "Не найдена"
    for kw in keywords:
        pattern = kw + r'.*?([\d\s,.]+\d)'
        match = re.search(pattern, full_text, re.IGNORECASE | re.DOTALL)
        if match:
            amount = match.group(1).strip().replace(' ', '').replace(',', '.')
            break

    date_match = re.search(r'(\d{2}\.\d{2}\.\d{4})', full_text)
    date = date_match.group(1) if date_match else "Не найдена"
    return date, amount


async def send_to_telegram(file_path):
    """Отправляет Excel файл в Telegram."""
    if not TELEGRAM_TOKEN or not CHAT_ID:
        print("❌ Ошибка: Не найдены ключи в файле .env!")
        return

    bot = Bot(token=TELEGRAM_TOKEN)
    try:
        await bot.send_message(chat_id=CHAT_ID, text="✅ Регламентный сбор счетов завершен!")
        with open(file_path, 'rb') as file:
            await bot.send_document(chat_id=CHAT_ID, document=file)
        print("📨 Отчет отправлен в Telegram!")
    except Exception as e:
        print(f"❌ Ошибка отправки: {e}. Проверьте соединение или CHAT_ID.")


def run_invoice_process():
    """Основная логика сбора данных из Gmail."""
    if not os.path.exists('token.json'):
        print("Ошибка: Нет token.json! Пройдите авторизацию Google.")
        return

    creds = Credentials.from_authorized_user_file('token.json', SCOPES)
    service = build('gmail', 'v1', credentials=creds)

    try:
        df_emails = pd.read_excel('senders.xlsx')
        email_list = df_emails['Email'].dropna().astype(str).tolist()
    except Exception as e:
        print(f"Ошибка чтения senders.xlsx: {e}")
        return

    all_data = []
    for email in email_list:
        query = f"from:{email.strip()} has:attachment newer_than:32d"
        results = service.users().messages().list(userId='me', q=query).execute()
        for msg in results.get('messages', []):
            m = service.users().messages().get(userId='me', id=msg['id']).execute()
            for part in m.get('payload', {}).get('parts', []):
                if part.get('filename') and part['filename'].lower().endswith('.pdf'):
                    att = service.users().messages().attachments().get(
                        userId='me', messageId=msg['id'], id=part['body']['attachmentId']).execute()

                    with open(part['filename'], 'wb') as f:
                        f.write(base64.urlsafe_b64decode(att['data']))

                    inv_date, inv_sum = extract_data_from_pdf(part['filename'])
                    all_data.append({
                        'Отправитель': email, 'Файл': part['filename'],
                        'Дата': inv_date, 'Сумма': inv_sum
                    })
                    print(f"[+] Обработан: {part['filename']} | Сумма: {inv_sum}")

    if all_data:
        report_name = 'Summary_Report.xlsx'
        pd.DataFrame(all_data).to_excel(report_name, index=False)
        # Отправляем в Telegram
        asyncio.run(send_to_telegram(report_name))
    else:
        print("Новых счетов за месяц не обнаружено.")


def main():
    print(f"🤖 Бот DigiBuh активен. Ожидаю 14-е число (Целевой ID: {CHAT_ID})")

    while True:
        now = datetime.datetime.now()

        # РЕГЛАМЕНТ: 14-е число, 09:00 утра
        if now.day == 14 and now.hour == 9 and now.minute == 0:
            print(f"📅 Наступило 14-е число. Запускаю процесс...")
            run_invoice_process()
            time.sleep(61)  # Чтобы не сработало дважды в одну минуту

        # Проверка времени каждую минуту
        time.sleep(60)


if __name__ == '__main__':
    main()