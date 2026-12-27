"""Run with: python -m pytest app/tests/modules/proz/test_expert_directory.py"""
from app.main import app
from app.modules.auth.services.auth_service import get_current_superuser


def test_every_expert_directory_route_is_admin_only():
    routes = [r for r in app.routes if "/proz/public/" in getattr(r, "path", "")]
    assert len(routes) >= 10
    for route in routes:
        assert get_current_superuser in [d.call for d in route.dependant.dependencies], route.path


def test_skill_list_for_sign_up_stays_open():
    [route] = [r for r in app.routes if getattr(r, "path", "") == "/api/v1/proz/specialties"]
    assert get_current_superuser not in [d.call for d in route.dependant.dependencies]
