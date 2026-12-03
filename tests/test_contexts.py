import json

import pytest

from crew_claude import CrewError, contexts
from crew_claude.paths import Home


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path)


def write(home, name, data):
    home.contexts.mkdir(parents=True, exist_ok=True)
    home.context_file(name).write_text(json.dumps(data))


def test_default_context_is_shipped_once(home):
    contexts.ensure_default(home)
    assert contexts.names(home) == ["default"]
    context = contexts.load(home, "default")
    assert set(context.models) == set(contexts.TIERS)
    assert context.effort == contexts.DEFAULT_EFFORT


def test_default_is_not_recreated_next_to_another_context(home):
    write(home, "company", {})
    contexts.ensure_default(home)
    assert contexts.names(home) == ["company"]


def test_an_edited_default_is_kept(home):
    write(home, "default", {"models": {"fast": "x"}})
    contexts.ensure_default(home)
    assert contexts.load(home, "default").models == {"fast": "x"}


def test_effort_overrides_one_role(home):
    write(home, "company", {"effort": {"worker": "high"}})
    effort = contexts.load(home, "company").effort
    assert effort["worker"] == "high"
    assert effort["judge"] == "high"
    assert effort["lead"] == "medium"


def test_missing_context_names_the_known_ones(home):
    write(home, "company", {})
    with pytest.raises(CrewError, match="No context 'personal'.*Contexts: company"):
        contexts.load(home, "personal")


@pytest.mark.parametrize(
    "data, message",
    [
        ({"models": {"cheap": "x"}}, "unknown key 'cheap' in 'models'"),
        ({"models": {"fast": ""}}, "models.fast"),
        ({"effort": {"worker": "extreme"}}, "effort.worker.*Allowed: low"),
        ({"effort": {"tester": "high"}}, "unknown key 'tester'"),
        ({"settings": []}, "'settings' must be an object"),
        ([], "must hold a JSON object"),
    ],
)
def test_invalid_context_files_are_refused(home, data, message):
    write(home, "bad", data)
    with pytest.raises(CrewError, match=message):
        contexts.load(home, "bad")


def test_broken_json_is_reported(home):
    home.contexts.mkdir(parents=True)
    home.context_file("bad").write_text("{")
    with pytest.raises(CrewError, match="not valid JSON"):
        contexts.load(home, "bad")


def test_binding_round_trip(home):
    assert contexts.bound(home, "api-12345678") is None
    contexts.bind(home, "api-12345678", "company")
    assert contexts.bound(home, "api-12345678") == "company"
    assert home.project_file("api-12345678").read_text() == "company\n"
