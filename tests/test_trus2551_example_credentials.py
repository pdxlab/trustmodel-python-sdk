"""TRUS-2551: the OAuth example scripts hold no credentials and never send a
request without them.

Two scripts under examples/ shipped real OAuth client secrets as fallback
defaults. These tests pin the fix: credentials come only from the
environment, a missing one stops the script before any network call, and the
secret is never printed.

No real credential appears here. The only secret-shaped value is synthetic.
"""

import ast
import importlib.util
import re
from pathlib import Path

import pytest
import requests

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"

SCRIPTS = {
    "agp_oauth_decide_e2e.py": ("AGP_AGENT_ID", "AGP_CLIENT_ID", "AGP_CLIENT_SECRET"),
    "edge_oauth_decide_e2e.py": ("EDGE_AGENT_ID", "EDGE_CLIENT_ID", "EDGE_CLIENT_SECRET"),
}

EXIT_MISSING_ENV = 64

# TrustModel's own credential formats (see .gitleaks.toml for their sources).
OAUTH_SECRET = re.compile(r"tmoa_[A-Za-z0-9_-]{20,}")
API_KEY = re.compile(r"tm-[a-z0-9]{2,8}-[0-9a-f]{8}_[0-9a-f]{32}")
CREDENTIAL_LITERAL = re.compile(r"""["']client_(?:id|secret)["']\s*:\s*["'][^"']+["']""")

SYNTHETIC_SECRET = "tmoa_" + "x" * 40


def _load(name):
    spec = importlib.util.spec_from_file_location(f"trus2551_{name[:-3]}", EXAMPLES / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def requests_sent(monkeypatch):
    """Record, and refuse, any HTTP request made through requests."""
    sent = []

    def refuse(self, *args, **kwargs):
        sent.append(args)
        raise AssertionError("the example sent a request")

    monkeypatch.setattr(requests.Session, "request", refuse)
    return sent


@pytest.mark.parametrize("script,names", sorted(SCRIPTS.items()))
def test_all_unset_exits_and_names_every_variable(
    script, names, monkeypatch, capsys, requests_sent
):
    for name in names:
        monkeypatch.delenv(name, raising=False)

    assert _load(script).main() == EXIT_MISSING_ENV

    err = capsys.readouterr().err
    for name in names:
        assert name in err
    assert requests_sent == []


@pytest.mark.parametrize("script,names", sorted(SCRIPTS.items()))
def test_only_the_secret_unset_names_only_the_secret(
    script, names, monkeypatch, capsys, requests_sent
):
    agent_var, id_var, secret_var = names
    monkeypatch.setenv(agent_var, "synthetic-agent")
    monkeypatch.setenv(id_var, "synthetic-client")
    monkeypatch.delenv(secret_var, raising=False)

    assert _load(script).main() == EXIT_MISSING_ENV

    err = capsys.readouterr().err
    assert secret_var in err
    assert agent_var not in err
    assert id_var not in err
    assert requests_sent == []


@pytest.mark.parametrize("script,names", sorted(SCRIPTS.items()))
def test_whitespace_only_value_counts_as_unset(script, names, monkeypatch, capsys, requests_sent):
    agent_var, id_var, secret_var = names
    monkeypatch.setenv(agent_var, "synthetic-agent")
    monkeypatch.setenv(id_var, "synthetic-client")
    monkeypatch.setenv(secret_var, "   ")

    assert _load(script).main() == EXIT_MISSING_ENV
    assert secret_var in capsys.readouterr().err
    assert requests_sent == []


@pytest.mark.parametrize("script", sorted(SCRIPTS))
def test_script_holds_no_credential_literal(script):
    source = (EXAMPLES / script).read_text(encoding="utf-8")

    assert not OAUTH_SECRET.search(source)
    assert not API_KEY.search(source)
    assert not CREDENTIAL_LITERAL.search(source)


@pytest.mark.parametrize("script", sorted(SCRIPTS))
def test_script_never_prints_the_secret(script):
    # The old scripts printed the last six characters of the secret.
    tree = ast.parse((EXAMPLES / script).read_text(encoding="utf-8"))
    printed = [
        node
        for call in ast.walk(tree)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "print"
        for arg in call.args
        for node in ast.walk(arg)
        if isinstance(node, ast.Name) and node.id == "client_secret"
    ]
    assert printed == []


def test_no_example_holds_a_trustmodel_credential():
    # Every example, not only the two that leaked.
    offenders = [
        path.name
        for path in sorted(EXAMPLES.glob("*.py"))
        if OAUTH_SECRET.search(path.read_text(encoding="utf-8"))
        or API_KEY.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_patterns_match_the_formats_they_guard():
    # Guards the guards: a pattern that matches nothing passes every test above.
    assert OAUTH_SECRET.search(SYNTHETIC_SECRET)
    assert API_KEY.search("tm-prod-" + "0" * 8 + "_" + "0" * 32)
    assert CREDENTIAL_LITERAL.search('"client_secret": "anything"')
