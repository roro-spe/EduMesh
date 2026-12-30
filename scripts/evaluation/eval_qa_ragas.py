"""在已记录的 RAG 样本上计算 RAGAS 四项指标。"""

from scripts.evaluation.common import data_parser, load_rows, output


def evaluate(rows):
    import asyncio
    import math

    from langchain_openai import ChatOpenAI
    from ragas import EvaluationDataset, evaluate as ragas_evaluate
    from ragas.embeddings import BaseRagasEmbeddings
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics import Faithfulness, ResponseRelevancy, LLMContextPrecisionWithReference, LLMContextRecall
    from backend.config import get_settings
    from backend.core.knowledge_base import BGEMEmbedder

    class LocalEmbeddings(BaseRagasEmbeddings):
        def embed_query(self, text):
            return BGEMEmbedder.get_instance().encode_query(text)[0]

        def embed_documents(self, texts):
            return BGEMEmbedder.get_instance().encode(texts)[0]

        async def aembed_query(self, text):
            return await asyncio.to_thread(self.embed_query, text)

        async def aembed_documents(self, texts):
            return await asyncio.to_thread(self.embed_documents, texts)

    settings = get_settings()
    judge = LangchainLLMWrapper(ChatOpenAI(model=settings.deepseek_model_chat,
        api_key=settings.deepseek_api_key, base_url=settings.deepseek_base_url, temperature=0))
    results = ragas_evaluate(
        dataset=EvaluationDataset.from_list(rows),
        metrics=[Faithfulness(), ResponseRelevancy(), LLMContextPrecisionWithReference(), LLMContextRecall()],
        llm=judge, embeddings=LocalEmbeddings(), raise_exceptions=True,
    )
    return {key: float(value) if math.isfinite(value) else None for key, value in results.to_pandas().select_dtypes("number").mean().items()}


if __name__ == "__main__":
    output(evaluate(load_rows(data_parser(__doc__).parse_args().dataset)))
