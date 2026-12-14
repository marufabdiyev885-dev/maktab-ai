# -*- coding: utf-8 -*-
import asyncio
import datetime as dt
import io
import os
import tempfile

import edge_tts
from geopy.distance import geodesic
from groq import Groq
import pandas as pd
import pytz
import requests
import streamlit as st
from streamlit_gsheets import GSheetsConnection
from streamlit_js_eval import get_geolocation
from streamlit_mic_recorder import mic_recorder

# --- 1. ASOSIY SOZLAMALAR ---
MAKTAB_NOMI = "1-sonli umumta'lim maktabi"
DIREKTOR_FIO = "Mahmudov Matyoqub Narzulloyevich"
ZAXIRA_MODEL = "llama-3.3-70b-versatile"

try:
    ASOSIY_PAROL = st.secrets["ASOSIY_PAROL"]
except Exception:
    ASOSIY_PAROL = "informatika2024"

try:
    MONITORING_KODI = st.secrets["MONITORING_KODI"]
except Exception:
    MONITORING_KODI = "admin777"

st.set_page_config(
    page_title=f"{MAKTAB_NOMI} - Rasmiy AI Boshqaruv Platformasi",
    page_icon="🏫",
    layout="wide",
    initial_sidebar_state="expanded",
    menu_items={
        "About": (
            f"# {MAKTAB_NOMI} AI tizimi\n"
            "Ushbu platforma maktab ma'muriyati, o'qituvchilari va o'quvchilari "
            "uchun raqamli yordamchi sifatida yaratilgan."
        )
    },
)

# MAKTAB KOORDINATALARI
MAKTAB_LAT = 39.4955640
MAKTAB_LON = 64.7924960
MAKTAB_KOORDINATASI = (MAKTAB_LAT, MAKTAB_LON)
RUXSAT_ETILGAN_MASOFA = 1  # 1 km

# --- 2. O'ZBEKISTON VAQTINI OLISH ---
uzb_tz = pytz.timezone("Asia/Tashkent")
hozir = dt.datetime.now(uzb_tz)
hozirgi_vaqt = hozir.time()

# --- 3. SECRETS TEKSHIRUVI ---
try:
    BOT_TOKEN = st.secrets["TELEGRAM_BOT_TOKEN"]
    GURUH_ID = st.secrets["TELEGRAM_GURUH_ID"]
    GROQ_API_KEY = st.secrets["GROQ_API_KEY"].strip()
    client = Groq(api_key=GROQ_API_KEY)
except Exception as e:
    st.error(
        f"Secrets (API kalitlar) sozlanmagan yoki xato: {e}. "
        "Iltimos, Streamlit Cloud Secrets sozlamalarini tekshiring."
    )
    st.stop()


@st.cache_data(ttl=3600)
def get_active_groq_model(api_key: str, cache_v: int = 2) -> str:
    excluded_tokens = (
        "whisper",
        "tts",
        "orpheus",
        "playai",
        "guard",
        "safeguard",
        "prompt-guard",
        "arabic",
    )
    try:
        temp_client = Groq(api_key=api_key)
        models = temp_client.models.list()
        ids = [m.id for m in models.data if getattr(m, "id", None)]

        if not ids:
            return ZAXIRA_MODEL

        chat_candidates = [
            mid
            for mid in ids
            if not any(tok in mid.lower() for tok in excluded_tokens)
        ]
        pool = chat_candidates if chat_candidates else ids

        preferred_list = [
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
            "llama-4-scout-17b-16e-instruct",
            "llama-4-maverick-17b-128e-instruct",
            "qwen/qwen3-32b",
            "gemma2-9b-it",
        ]
        for pref in preferred_list:
            if pref in pool:
                return pref

        for mid in pool:
            low = mid.lower()
            if "llama" in low or "qwen" in low or "gemma" in low or "mistral" in low:
                return mid

        return pool[0]
    except Exception:
        return ZAXIRA_MODEL


GROQ_MODEL = get_active_groq_model(GROQ_API_KEY, cache_v=2)


# --- 4. ROBOT KO'RINISHI VA OVOZ FUNKSIYALARI ---
def render_robot(size_px: int = 72):
    st.markdown(
        f"<div style='text-align:center; font-size:{size_px}px; line-height:1.1;'>🤖</div>",
        unsafe_allow_html=True,
    )


async def _save_tts_to_file(text: str, output_path: str):
    communicate = edge_tts.Communicate(text, "uz-UZ-SardorNeural")
    await communicate.save(output_path)


def generate_uz_voice(text: str):
    try:
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".mp3")
        tmp_path = tmp.name
        tmp.close()

        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                new_loop = asyncio.new_event_loop()
                new_loop.run_until_complete(_save_tts_to_file(text, tmp_path))
                new_loop.close()
            else:
                loop.run_until_complete(_save_tts_to_file(text, tmp_path))
        except RuntimeError:
            asyncio.run(_save_tts_to_file(text, tmp_path))

        if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
            return tmp_path
    except Exception:
        pass
    return None


# --- 5. GOOGLE SHEETS FUNKSIYASI ---
def davomatni_gsheetsga_yoz(ism: str, holat: str) -> bool:
    try:
        conn = st.connection("gsheets", type=GSheetsConnection)
        try:
            df = conn.read(ttl=0)
            if df is None or df.empty:
                df = pd.DataFrame(columns=["Sana", "Vaqt", "F.I.SH", "Holat"])
        except Exception:
            df = pd.DataFrame(columns=["Sana", "Vaqt", "F.I.SH", "Holat"])

        yangi_qator = pd.DataFrame(
            {
                "Sana": [hozir.strftime("%d.%m.%Y")],
                "Vaqt": [hozir.strftime("%H:%M:%S")],
                "F.I.SH": [ism],
                "Holat": [holat],
            }
        )
        df = pd.concat([df, yangi_qator], ignore_index=True)
        conn.update(data=df)
        return True
    except Exception as e:
        st.error(f"Google Sheets xatosi: {e}")
        return False


# --- 6. LOG-IN TIZIMI ---
if "authenticated" not in st.session_state:
    st.session_state.authenticated = False

if not st.session_state.authenticated:
    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        st.title("🏫 " + MAKTAB_NOMI)
        st.subheader("Raqamli Boshqaruv Platformasi")
        p_in = st.text_input("Kirish paroli:", type="password")
        if st.button("Tizimga kirish", use_container_width=True):
            if p_in == ASOSIY_PAROL:
                st.session_state.authenticated = True
                st.rerun()
            else:
                st.error("Parol noto'g'ri!")
    st.stop()

# --- 7. SIDEBAR MENYU ---
with st.sidebar:
    render_robot(size_px=76)
    st.title("Asosiy Menyu")
    st.write(f"👤 **Direktor:**\n{DIREKTOR_FIO}")
    st.caption(f"🧠 Faol model: `{GROQ_MODEL}`")
    st.divider()
    menu = st.radio(
        "Bo'limni tanlang:",
        ["🤖 AI Muloqot", "👩‍🏫 AI O'qituvchi", "📊 Jurnal Monitoringi", "📍 GPS Davomat"],
    )
    st.divider()
    if st.button("🚪 Chiqish", use_container_width=True):
        st.session_state.authenticated = False
        st.rerun()

# --- 8. BO'LIMLAR ---

# 🤖 AI MULOQOT
if menu == "🤖 AI Muloqot":
    st.title("🤖 Maktab AI Yordamchisi")
    st.caption(f"Savollaringizga AI orqali javob oling ({GROQ_MODEL})")

    if "messages" not in st.session_state:
        st.session_state.messages = []

    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    savol = st.chat_input("Metodik yordam yoki ma'lumot kerakmi?")
    if savol:
        st.session_state.messages.append({"role": "user", "content": savol})
        with st.chat_message("user"):
            st.markdown(savol)

        with st.chat_message("assistant"):
            try:
                res = client.chat.completions.create(
                    messages=[{"role": "system", "content": "Sen maktab IT yordamchisisan."}]
                    + st.session_state.messages[-5:],
                    model=GROQ_MODEL,
                )
                ans = res.choices[0].message.content
                st.markdown(ans)
                st.session_state.messages.append({"role": "assistant", "content": ans})
            except Exception as e:
                st.error(f"AI bilan aloqa uzildi: {e}")

# 👩‍🏫 AI O'QITUVCHI
elif menu == "👩‍🏫 AI O'qituvchi":
    st.title("👩‍🏫 Virtual Robot O'qituvchi")

    if "dars_active" not in st.session_state:
        st.session_state.dars_active = False
    if "lesson_history" not in st.session_state:
        st.session_state.lesson_history = []

    if not st.session_state.dars_active:
        mavzu_input = st.text_input("Dars mavzusini kiriting:", placeholder="Masalan: Quyosh tizimi")
        if st.button("🚀 Darsni boshlash"):
            if mavzu_input.strip():
                st.session_state.current_mavzu = mavzu_input.strip()
                st.session_state.dars_active = True
                try:
                    res = client.chat.completions.create(
                        messages=[
                            {
                                "role": "system",
                                "content": "Sen maktab o'qituvchisisan. Mavzuni qisqa va qiziqarli boshla.",
                            },
                            {
                                "role": "user",
                                "content": f"{st.session_state.current_mavzu} haqida darsni boshla.",
                            },
                        ],
                        model=GROQ_MODEL,
                    )
                    st.session_state.lesson_history.append(
                        {"role": "assistant", "content": res.choices[0].message.content}
                    )
                    st.rerun()
                except Exception as e:
                    st.error(f"Darsni boshlashda AI bilan aloqa uzildi: {e}")
                    st.session_state.dars_active = False
            else:
                st.warning("Avval dars mavzusini kiriting.")
    else:
        col_anim, col_info = st.columns([1, 2])
        with col_anim:
            render_robot(size_px=120)
        with col_info:
            st.subheader(f"📖 Mavzu: {st.session_state.current_mavzu}")
            if st.button("❌ Darsni yakunlash"):
                st.session_state.dars_active = False
                st.session_state.lesson_history = []
                st.rerun()

        st.divider()
        for m in st.session_state.lesson_history:
            with st.chat_message(m["role"]):
                st.write(m["content"])

        if st.session_state.lesson_history and st.session_state.lesson_history[-1]["role"] == "assistant":
            v_text = st.session_state.lesson_history[-1]["content"][:800]
            v_file = generate_uz_voice(v_text)
            if v_file:
                st.audio(v_file, format="audio/mp3", autoplay=True)

        audio_data = mic_recorder(
            start_prompt="🎤 Savol berish",
            stop_prompt="✅ Yuborish",
            key="robot_mic",
        )
        if audio_data and audio_data.get("bytes"):
            try:
                audio_bio = io.BytesIO(audio_data["bytes"])
                audio_bio.name = "audio.wav"
                trans = client.audio.transcriptions.create(
                    file=audio_bio,
                    model="whisper-large-v3",
                    language="uz",
                )
                user_say = (trans.text or "").strip()
                if user_say:
                    st.session_state.lesson_history.append({"role": "user", "content": user_say})
                    res_j = client.chat.completions.create(
                        messages=[
                            {
                                "role": "system",
                                "content": f"Sen {st.session_state.current_mavzu} bo'yicha ustozsan.",
                            }
                        ]
                        + st.session_state.lesson_history[-4:],
                        model=GROQ_MODEL,
                    )
                    st.session_state.lesson_history.append(
                        {"role": "assistant", "content": res_j.choices[0].message.content}
                    )
                    st.rerun()
            except Exception as e:
                st.error(f"Ovozni qayta ishlashda xatolik yuz berdi: {e}")

# 📊 JURNAL MONITORINGI
elif menu == "📊 Jurnal Monitoringi":
    st.title("📊 eMaktab Monitoring Tizimi")
    m_input = st.text_input("Monitoring kodi:", type="password")
    if m_input == MONITORING_KODI:
        j_fayl = st.file_uploader("eMaktab Excel faylini yuklang", type=["xlsx", "xls", "html"])
        if j_fayl:
            try:
                if j_fayl.name.lower().endswith(("xlsx", "xls")):
                    df_j = pd.read_excel(j_fayl)
                else:
                    df_j = pd.read_html(j_fayl)[0]

                st.success("Fayl tahlil qilinmoqda...")
                st.dataframe(df_j, use_container_width=True)

                if st.button("📢 Natijalarni Telegramga yuborish"):
                    resp = requests.post(
                        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                        json={
                            "chat_id": GURUH_ID,
                            "text": f"📊 {MAKTAB_NOMI}: Jurnal hisoboti yuklandi.",
                        },
                        timeout=10,
                    )
                    if resp.status_code == 200:
                        st.success("Telegramga yuborildi!")
                    else:
                        st.error("Telegramga yuborishda xatolik bo'ldi.")
            except Exception as e:
                st.error(f"Faylni o'qib bo'lmadi: {e}")
    else:
        st.warning("Ushbu bo'lim faqat ma'muriyat uchun.")

# 📍 GPS DAVOMAT
elif menu == "📍 GPS Davomat":
    st.title("📍 Smart GPS Davomat")
    st.write(f"Bugungi sana: {hozir.strftime('%d.%m.%Y')}")

    with st.spinner("🛰 GPS aniqlanmoqda..."):
        loc = get_geolocation()

    if loc and isinstance(loc, dict) and "coords" in loc:
        try:
            upos = (loc["coords"]["latitude"], loc["coords"]["longitude"])
            masofa = geodesic(upos, MAKTAB_KOORDINATASI).km

            if masofa <= RUXSAT_ETILGAN_MASOFA:
                st.success(f"📍 Siz maktab hududidasiz! (Masofa: {round(masofa * 1000)} m)")
                ism = st.text_input("To'liq ism-sharifingizni kiriting:")
                if st.button("✅ Kelganimni tasdiqlash"):
                    if ism.strip():
                        if davomatni_gsheetsga_yoz(ism.strip(), "KELDI"):
                            st.balloons()
                            st.success("Davomat saqlandi!")
                    else:
                        st.error("Ismni kiriting!")
            else:
                st.error(f"Siz maktab hududida emassiz! (Masofa: {round(masofa * 1000)} m)")
        except Exception as e:
            st.error(f"GPS ma'lumotini o'qishda xatolik: {e}")
    else:
        st.warning("Iltimos, brauzeringizda lokatsiyaga ruxsat bering.")
