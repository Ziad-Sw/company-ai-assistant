"""
FastAPI app — نقطة الدخول للـbackend.

التشغيل (من فولدر backend/، والـvenv مفعّلة):
    uvicorn app.main:app --reload        # dev (شغال على ويندوز بالصدفة — subprocess)
    python run.py                        # بينفّذ بدون reload، بيجبر SelectorLoop على ويندوز

ملاحظة: uvicorn 0.54 على ويندوز بيعمل ProactorEventLoop افتراضياً (بغضّ النظر عن
الـpolicy)، والـcheckpointer (psycopg async) محتاج Selector — فمسار no-reload العادي
بيتعطّل؛ `run.py` بيتخطّى الـloop factory ويجبر Selector. الـ`--reload` بيشتغل لأن
الـsubprocess بيعيد الاستيراد.
"""

import asyncio
import os
import sys
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agent.graph import close_checkpointer, open_checkpointer
from app.api import admin_documents, admin_employees, chat, conversations, me, models
from app.core.config import get_settings

# psycopg async (الـcheckpointer) مش بيشتغل على ProactorEventLoop الافتراضي في
# ويندوز — لازم SelectorEventLoop. uvicorn --reload بيستخدم selector أصلاً
# (subprocess)، وده بيغطي TestClient وأي loop بيتعمل بعد الاستيراد. لينكس مفيش تغيير.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# session.py وsupabase_client.py وembeddings.py بيقروا الـkeys من os.environ
# مباشرة (lazy، أول request)، فلازم الـ.env يتحمّل هنا. config.py بيقرا الـ.env لوحده.
load_dotenv()
# fail fast: من غير الـkey ده /chat كان هيقع جوه الـstream بعد ما الـ200 اتبعتت
# للـclient، فيوصله رد مقطوع من غير ولا error event.
get_settings()

FRONTEND_DEV_ORIGIN = "http://localhost:3000"


def _allowed_origins() -> list[str]:
    """Comma-separated CORS_ORIGINS env var; falls back to local Next.js dev origin."""
    raw = os.environ.get("CORS_ORIGINS", "")
    origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]
    return origins or [FRONTEND_DEV_ORIGIN]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """الـcheckpointer pool بيتفتح مع الـapp ويتقفل معاه (fail fast لو الداتابيز مش متاحة)."""
    await open_checkpointer()
    try:
        yield
    finally:
        await close_checkpointer()


app = FastAPI(title="Company AI Assistant API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    # PATCH/DELETE لـendpoints إدارة المستندات (Phase 3 — PRD 10.5).
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
    # من غيرها الـbrowser مش هيسمح للـfrontend يقرا الـconversation_id بتاع المحادثة الجديدة.
    expose_headers=["X-Conversation-Id"],
)


@app.get("/health")
async def health() -> dict[str, str]:
    """Lightweight liveness probe for Railway."""
    return {"status": "ok"}

app.include_router(chat.router)
app.include_router(conversations.router)
app.include_router(me.router)
app.include_router(models.router)
app.include_router(admin_documents.router)
app.include_router(admin_employees.router)
