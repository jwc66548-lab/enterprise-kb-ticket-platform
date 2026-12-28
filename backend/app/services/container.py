"""依赖容器：集中构建所有服务实例，便于依赖注入、测试替换与脚本复用。"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db.session import build_engine, build_session_factory, init_db
from app.services.cache import BaseCache, build_cache
from app.services.document_service import DocumentService
from app.services.embedding import BaseEmbedder, build_embedder
from app.services.keyword_index import KeywordIndex
from app.services.llm import BaseLLM, build_llm
from app.services.rag import RAGService
from app.services.rerank import HeuristicReranker
from app.services.retriever import HybridRetriever
from app.services.ticket_service import TicketService
from app.services.vector_store import VectorStore


@dataclass
class Container:
    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    embedder: BaseEmbedder
    vector_store: VectorStore
    keyword_index: KeywordIndex
    retriever: HybridRetriever
    llm: BaseLLM
    cache: BaseCache
    documents: DocumentService
    tickets: TicketService
    rag: RAGService

    def close(self) -> None:
        self.cache.close()
        self.engine.dispose()


def build_container(settings: Settings) -> Container:
    settings.ensure_dirs()
    engine = build_engine(settings.database_url, echo=settings.db_echo)
    init_db(engine)
    session_factory = build_session_factory(engine)

    embedder = build_embedder(settings)
    vector_store = VectorStore(session_factory, embedder)
    keyword_index = KeywordIndex(session_factory)
    reranker = HeuristicReranker()
    retriever = HybridRetriever(session_factory, embedder, vector_store, keyword_index, reranker, settings)
    llm = build_llm(settings)
    cache = build_cache(settings.redis_url)

    documents = DocumentService(session_factory, embedder, vector_store, keyword_index, settings)
    tickets = TicketService(session_factory, settings)
    rag = RAGService(session_factory, retriever, llm, cache, settings)

    return Container(
        settings=settings,
        engine=engine,
        session_factory=session_factory,
        embedder=embedder,
        vector_store=vector_store,
        keyword_index=keyword_index,
        retriever=retriever,
        llm=llm,
        cache=cache,
        documents=documents,
        tickets=tickets,
        rag=rag,
    )
