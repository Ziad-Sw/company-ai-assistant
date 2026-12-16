"""
بناء الـgraph بتاع الـagent (LangGraph) — الفلو الموثّق في PRD قسم 6 + Phase 2.

    reset_turn_state
      → load_history
      → rewrite_question
      → decide_category
      → check_permission ─┬─ denied ──────────────────────────────────→ END
                          └─ allowed
      → select_action ────┬─ retrieve ─┬─ not_found ──────────────────→ END
                          │            └─ verify
                          │                → self_check ─┬─ not_found → END
                          │                              └─ respond → END
                          └─ tool_gate ─┬─ (interrupt → approve) → END
                                        └─ (cancel) → END

- reset_turn_state أول node في أي /chat جديد: بيفرّغ outcome/chunks/tool من
  الدور اللي فات قبل load_history، فالرد والمصادر بيعتمدوا على الدور الحالي
  بس. الاستئناف من /approve بيبدأ من tool_gate فمابيعدّيش من reset_turn_state.
- rewrite_question قبل الـcategory routing: بيحوّل سؤال المتابع لسؤال مستقل،
  والـnodes اللي بعده بتقرا `standalone_question` بدل question — منطقها نفسه
  ما اتغيّرش.
- select_action بعد check_permission (الصلاحية قبل أي tool — Tech-Stack §5):
  tool من السجل، أو مسار RAG العادي. الـtool_gate بيعمل `interrupt()` قبل
  تنفيذ أي tool بـrequires_approval=True، والاستئناف من /chat/{id}/approve.

**الـcheckpointer:** `AsyncPostgresSaver` (langgraph-checkpoint-postgres 3.2.1)
على نفس `DATABASE_URL` بتاع session.py — `interrupt()` محتاج checkpointer عشان
يقدر يستأنف عبر turns. الحالة بقت في Postgres (tables: checkpoints/
checkpoint_blobs/checkpoint_writes — migration 007)، فالـpending approval بيفضل
موجود بعد restart/redeploy/worker تاني (كان MemorySaver in-process وبيضيع).
الـpool بيتفتح في lifespan (`open_checkpointer`) ويتقفل عند shutdown
(`close_checkpointer`). `thread_id` = `conversation_id`.
ملاحظة: الـcheckpoints مش بتتمسح تلقائياً — الـretention/التنظيف في الـBacklog.

تلات مخارج شرطية للـRAG، كلها بتوصل لنفس اللي المستخدم بيشوفه: الرفض برسالته
(PRD نقطة 5)، والرد الجاهز "مش لاقي" (نقطة 6) — مرة من الـretrieval (مفيش
chunks واقعة في النطاق) ومرة من الـself_check (فيه chunks بس مش فيها إجابة).

self_check بين retrieve وrespond عن قصد: الرد بيتبعت streaming أول ما respond
بيبدأ يكتب، فمفيش فرصة نفحص الإجابة بعد ما المستخدم شافها — الفحص بيحصل على
الـcontext قبل التوليد.
"""

import os

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.agent.nodes import (
    check_permission,
    decide_category,
    general_response,
    load_history,
    reset_turn_state,
    respond,
    retrieve,
    rewrite_question,
    route_after_action,
    route_after_category,
    route_after_permission,
    route_after_retrieve,
    route_after_self_check,
    select_action,
    self_check,
    tool_gate,
)
from app.agent.state import AgentState


_POOL_MIN_SIZE = 1
_POOL_MAX_SIZE = 4
_POOL_OPEN_TIMEOUT_SECONDS = 10.0

# الـserde بيسجّل RetrievedChunk صريحاً: الـstate بيحتفظ بيه في الـcheckpoint،
# ومن غير التسجيل ده LangGraph بيحذّر إنه هيتمنع في نسخة جاية.
_SERDE = JsonPlusSerializer(allowed_msgpack_modules=[("app.rag.retrieval", "RetrievedChunk")])

_checkpointer_pool: AsyncConnectionPool | None = None
_compiled_graph: CompiledStateGraph | None = None


def build_graph(checkpointer: AsyncPostgresSaver | None = None) -> CompiledStateGraph:
    """يبني الـgraph المشروط ويُجمّعه. checkpointer=None للفحص الهيكلي (test_self_check)."""
    graph: StateGraph = StateGraph(AgentState)
    graph.add_node("reset_turn_state", reset_turn_state)
    graph.add_node("load_history", load_history)
    graph.add_node("rewrite_question", rewrite_question)
    graph.add_node("decide_category", decide_category)
    graph.add_node("general_response", general_response)
    graph.add_node("check_permission", check_permission)
    graph.add_node("select_action", select_action)
    graph.add_node("retrieve", retrieve)
    graph.add_node("self_check", self_check)
    graph.add_node("respond", respond)
    graph.add_node("tool_gate", tool_gate)
    graph.add_edge(START, "reset_turn_state")
    graph.add_edge("reset_turn_state", "load_history")
    graph.add_edge("load_history", "rewrite_question")
    graph.add_edge("rewrite_question", "decide_category")
    # سؤال عام (تحية/قدرات/شكر) → رد مباشر بدون صلاحية ولا retrieval؛ غير كده → الفحص المعتاد.
    graph.add_conditional_edges(
        "decide_category",
        route_after_category,
        {"general": "general_response", "check_permission": "check_permission"},
    )
    graph.add_edge("general_response", END)
    graph.add_conditional_edges(
        "check_permission", route_after_permission, {"denied": END, "select_action": "select_action"}
    )
    graph.add_conditional_edges(
        "select_action", route_after_action, {"tool": "tool_gate", "retrieve": "retrieve"}
    )
    graph.add_conditional_edges("retrieve", route_after_retrieve, {"verify": "self_check", "not_found": END})
    graph.add_conditional_edges("self_check", route_after_self_check, {"respond": "respond", "not_found": END})
    graph.add_edge("tool_gate", END)
    graph.add_edge("respond", END)
    return graph.compile(checkpointer=checkpointer)


def _build_checkpointer_pool() -> AsyncConnectionPool:
    """Pool على نفس `DATABASE_URL` بتاع session.py — مفيش connection string تاني."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL مش موجود في الـ.env — راجع .env.example")
    return AsyncConnectionPool(
        conninfo=url,
        min_size=_POOL_MIN_SIZE,
        max_size=_POOL_MAX_SIZE,
        open=False,
        kwargs={
            # autocommit مطلوب لـsetup/DDL وCREATE INDEX؛ الـcheckpointer بيستخدم
            # cursors على connection autocommit زي from_conn_string بتاع الـlibrary.
            "autocommit": True,
            # نفس إعدادات session.py: إيقاف prepared statements (يشتغل على أي pooler)
            # وSSL إجباري (Supabase بيرفض الاتصال من غيره).
            "prepare_threshold": None,
            "sslmode": "require",
            "row_factory": dict_row,
        },
    )


async def open_checkpointer() -> None:
    """يفتح الـpool ويبني الـgraph مرة واحدة عند startup — fail fast لو الداتابيز مش متاحة."""
    global _checkpointer_pool, _compiled_graph
    if _compiled_graph is not None:
        return
    pool = _build_checkpointer_pool()
    try:
        await pool.open(wait=True, timeout=_POOL_OPEN_TIMEOUT_SECONDS)
    except Exception:
        # فشل startup: نقفل الـpool قبل ما نرمي الخطأ عشان مايفضلش tasks شغالة.
        await pool.close()
        raise
    _checkpointer_pool = pool
    _compiled_graph = build_graph(AsyncPostgresSaver(pool, serde=_SERDE))


def get_compiled_graph() -> CompiledStateGraph:
    """الـgraph الجاهز — بيتفتح في lifespan؛ أي استخدام قبله/بعده خطأ برمجي."""
    if _compiled_graph is None:
        raise RuntimeError(
            "الـcheckpointer مش مفتوح — open_checkpointer() لازم يتنادى في lifespan"
        )
    return _compiled_graph


def is_checkpointer_open() -> bool:
    """هل الـpool/الـgraph مفتوحين دلوقتي؟ (health/تشخيص، وبيستخدمه restart test)."""
    return _compiled_graph is not None


async def close_checkpointer() -> None:
    """يقفل الـpool ويفرّغ الـglobals — lifespan shutdown (وبيتعاد استخدامه في restart test)."""
    global _checkpointer_pool, _compiled_graph
    pool, _checkpointer_pool = _checkpointer_pool, None
    _compiled_graph = None
    if pool is not None:
        await pool.close()
