"""Run with: python -m pytest app/tests/modules/tasks/test_client_data_access.py"""
from app.main import app
from app.modules.auth.services.auth_service import get_current_superuser, get_current_user

TASKS = "/api/v1/tasks"
# Sending a request needs no account. A proposal opens with the secret link its client was emailed.
OPEN = {
    ("POST", f"{TASKS}/service-requests"),
    ("POST", f"{TASKS}/business-requests"),
    ("GET", f"{TASKS}/public/proposals/{{token}}"),
}


def _task_routes():
    return [r for r in app.routes if getattr(r, "path", "").startswith(TASKS + "/")]


def _checks(dependant):
    found = {dependant.call}
    for dependency in dependant.dependencies:
        found |= _checks(dependency)
    return found


def test_only_the_expected_task_routes_are_open():
    open_routes = {
        (method, route.path)
        for route in _task_routes()
        for method in route.methods
        if not _checks(route.dependant) & {get_current_user, get_current_superuser}
    }
    assert open_routes == OPEN


def test_reading_a_client_request_is_admin_only():
    paths = {f"{TASKS}/service-requests/{{request_id}}", f"{TASKS}/business-requests/{{request_id}}"}
    routes = [r for r in _task_routes() if r.path in paths]
    assert {r.path for r in routes} == paths
    for route in routes:
        assert get_current_superuser in _checks(route.dependant), route.path
