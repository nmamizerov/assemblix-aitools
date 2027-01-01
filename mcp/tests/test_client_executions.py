import json

import httpx
import pytest
import respx

from assemblix_mcp.client import AssemblixAPIError, AssemblixClient


def _client():
    return AssemblixClient(base_url="http://api.test", api_key="sk_k")


@respx.mock
async def test_execute_workflow_task_mode_body():
    route = respx.post("http://api.test/api/workflows/w1/execute").mock(
        return_value=httpx.Response(200, json={"executionId": "e1", "status": "running"})
    )
    result = await _client().execute_workflow("w1", input={"message": "hi"}, task=True)
    assert result["executionId"] == "e1"
    body = route.calls.last.request.content
    assert b'"input"' in body
    assert b'"task"' in body
    assert b"project_id" not in body and b"projectId" not in body


@respx.mock
async def test_get_task_result():
    respx.get("http://api.test/api/workflows/task/e1").mock(
        return_value=httpx.Response(200, json={"executionId": "e1", "status": "completed"})
    )
    result = await _client().get_task_result("e1")
    assert result["status"] == "completed"


@respx.mock
async def test_list_executions_snake_query():
    route = respx.get("http://api.test/api/executions/").mock(
        return_value=httpx.Response(200, json={"data": [], "total": 0, "page": 1, "limit": 50})
    )
    await _client().list_executions(workflow_id="w1")
    params = route.calls.last.request.url.params
    # project_id is never sent — the server derives it from the key.
    assert "project_id" not in params
    assert params["workflow_id"] == "w1"


@respx.mock
async def test_list_in_flight():
    respx.get("http://api.test/api/executions/in-flight").mock(
        return_value=httpx.Response(200, json=[{"id": "e1", "status": "RUNNING"}])
    )
    assert await _client().list_in_flight() == [{"id": "e1", "status": "RUNNING"}]


@respx.mock
async def test_get_cost_summary_sends_dates():
    route = respx.get("http://api.test/api/executions/cost-summary").mock(
        return_value=httpx.Response(200, json={"totalRuns": 0, "days": []})
    )
    await _client().get_cost_summary(since="2026-10-01")
    params = route.calls.last.request.url.params
    assert params["since"] == "2026-10-01"
    assert "until" not in params


@respx.mock
async def test_list_executions_can_include_debug():
    route = respx.get("http://api.test/api/executions/").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    await _client().list_executions(include_debug=True)
    assert route.calls.last.request.url.params["include_debug"] == "true"


@respx.mock
async def test_start_draft_run_returns_id_from_first_event():
    route = respx.post("http://api.test/api/workflows/w1/execute/debug").mock(
        return_value=httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=(
                ": keepalive\n\n"
                'event: execution_started\ndata: {"execution_id": "e1"}\n\n'
                'event: step_start\ndata: {"execution_id": "e1"}\n\n'
            ),
        )
    )
    execution_id = await _client().start_draft_run(
        "w1", input={"message": "hi"}, project_state={"a": 1}
    )
    assert execution_id == "e1"
    assert json.loads(route.calls.last.request.content) == {
        "input": {"message": "hi"},
        "projectState": {"a": 1},
    }


@respx.mock
async def test_start_draft_run_raises_when_run_does_not_start():
    respx.post("http://api.test/api/workflows/w1/execute/debug").mock(
        return_value=httpx.Response(200, text='event: error\ndata: {"error": "Timeout"}\n\n')
    )
    with pytest.raises(AssemblixAPIError, match="Timeout"):
        await _client().start_draft_run("w1", input={})


@respx.mock
async def test_start_draft_run_reports_refused_key():
    respx.post("http://api.test/api/workflows/w1/execute/debug").mock(
        return_value=httpx.Response(403, json={"detail": "Use a project management key"})
    )
    with pytest.raises(AssemblixAPIError, match="403: Use a project management key"):
        await _client().start_draft_run("w1", input={})
