"""
مشغّل محلي مخصّص لويندوز — بيجبر uvicorn يستخدم `SelectorEventLoop` بدل
`ProactorEventLoop` الافتراضي.

السبب: uvicorn 0.54 بيعيد `asyncio.ProactorEventLoop` كـloop factory على ويندوز
**بغضّ النظر عن الـevent loop policy** (اتأكد بـ`Config.get_loop_factory`)، فالـpolicy
اللي في `app/main.py` وقت الاستيراد ما بتأثرش، والـcheckpointer (psycopg async)
بيقع بـ"Psycopg cannot use the 'ProactorEventLoop'". الـ`--reload` بيشتغل بالصدفة.
`run.py` بيتخطّى الـfactory ويجبر Selector — بيصلّح الطريقتين (مع/بدون reload).

**الإنتاج (Linux، Tech-Stack §8) ما اتأثرش ولا بيحتاج `run.py`** — ده local dev
launcher لويندوز بس؛ على Linux الـProactor مش موجود أصلاً.

التشغيل (من فولدر backend/، والـvenv مفعّلة):
    python run.py
"""
import asyncio
import sys

import uvicorn

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    _config = uvicorn.Config("app.main:app", host="127.0.0.1", port=8000, loop="asyncio")
    # uvicorn 0.36+ بيستخدم get_loop_factory() بدل setup_event_loop؛ بنتخطّاه لـSelector.
    _config.get_loop_factory = lambda: asyncio.SelectorEventLoop  # type: ignore[method-assign]
    uvicorn.Server(_config).run()
else:
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)