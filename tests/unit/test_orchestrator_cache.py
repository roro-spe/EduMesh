from backend.core.orchestrator import AgentType, Orchestrator


def test_graph_cache_keeps_checkpointed_variants_separate():
    orchestrator = Orchestrator()
    checkpointed = orchestrator.get_graph(AgentType.QA)
    stateless = orchestrator.get_graph(AgentType.QA, checkpointed=False)
    assert checkpointed.checkpointer is not None
    assert stateless.checkpointer is None
    assert stateless is orchestrator.get_graph(AgentType.QA, checkpointed=False)


def test_all_agent_types_compile():
    orchestrator = Orchestrator()
    assert len(AgentType) == 6
    for agent_type in AgentType:
        graph = orchestrator.get_graph(agent_type, checkpointed=False)
        assert graph.nodes
