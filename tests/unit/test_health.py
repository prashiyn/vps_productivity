def test_health_module_imports():
    from app.api.health import health

    result = health()
    assert result["status"] == "ok"
    assert "llm_tasks_configured" in result
