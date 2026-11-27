# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Helper models must follow the configured provider, not assume Google."""

from types import SimpleNamespace

from pydantic import SecretStr
import pytest

from artemis.config.llm import LLMConfig, _expand_default_into_nodes
from artemis.config.settings import settings
from artemis.llm.router import ModelFactory
from artemis.memory import chunking
from artemis.services import llm as llm_service

JUDGES = ("planner_validation", "validator_pixel_safety_net")


def config(provider: str, nodes: dict | None = None) -> LLMConfig:
    default = {
        "provider": provider,
        "model": "main-model",
        "api_base": "https://gateway.example/v1",
        "fallback": {"provider": provider, "model": "backup-model"},
    }
    return LLMConfig.model_validate(
        _expand_default_into_nodes({"default": default, "nodes": nodes or {}})
    )


@pytest.fixture
def no_google_key(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", None)


@pytest.fixture
def clients(monkeypatch):
    """Record which client each helper would build."""
    built = {"google": [], "other": []}
    monkeypatch.setattr(
        llm_service,
        "get_google_llm",
        lambda model_name, **kwargs: built["google"].append(model_name) or "google-client",
    )
    monkeypatch.setattr(
        ModelFactory,
        "get_model",
        classmethod(lambda cls, endpoint: built["other"].append(endpoint) or "other-client"),
    )
    return built


@pytest.mark.parametrize("judge", JUDGES)
def test_judges_use_the_configured_model_without_google(judge):
    chosen = config("openai").get_agent(judge)

    assert (chosen.provider, chosen.model) == ("openai", "main-model")
    assert chosen.api_base == "https://gateway.example/v1"
    assert chosen.temperature == 0.0
    assert (chosen.fallback.provider, chosen.fallback.model) == ("openai", "backup-model")


@pytest.mark.parametrize("judge", JUDGES)
def test_judges_keep_the_gemini_default_for_google(judge):
    assert config("google").get_agent(judge).model == "gemini-3.5-flash-lite"


@pytest.mark.parametrize("judge", JUDGES)
def test_a_judge_override_is_honoured(judge):
    chosen = config("openai", {judge: {"model": "small-model"}}).get_agent(judge)

    assert (chosen.provider, chosen.model, chosen.temperature) == ("openai", "small-model", 0.0)


@pytest.mark.parametrize(
    ("chunking_model", "expected"),
    [("my-capsule-model", "my-capsule-model"), ("gemini-3.8-flash", "main-model")],
)
def test_capsule_runs_on_the_configured_provider(no_google_key, clients, chunking_model, expected):
    ctx = SimpleNamespace(llm_config=config("openai"))

    assert chunking._create_capsule_llm(ctx, chunking_model) == "other-client"

    [endpoint] = clients["other"]
    assert endpoint.provider.value == "openai"
    assert endpoint.model_name == expected
    assert endpoint.api_base == "https://gateway.example/v1"
    assert clients["google"] == []


def test_capsule_fallback_runs_on_the_fallback_role(no_google_key, clients):
    ctx = SimpleNamespace(llm_config=config("openai"))

    chunking._create_capsule_llm(ctx, "backup-model", use_fallback=True)

    assert [endpoint.model_name for endpoint in clients["other"]] == ["backup-model"]


def test_capsule_stays_on_google_for_a_google_setup(no_google_key, clients):
    ctx = SimpleNamespace(llm_config=config("google"))

    assert chunking._create_capsule_llm(ctx, "gemini-3.8-flash") == "google-client"
    assert clients["other"] == []


def test_a_gemini_capsule_model_still_uses_an_available_google_key(monkeypatch, clients):
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", SecretStr("test-key"))
    ctx = SimpleNamespace(llm_config=config("openai"))

    assert chunking._create_capsule_llm(ctx, "gemini-3.8-flash") == "google-client"
    assert chunking._create_capsule_llm(ctx, "my-capsule-model") == "other-client"


@pytest.mark.parametrize("provider", ["openai", "google"])
def test_capsule_fallback_model_matches_the_setup(provider):
    ctx = SimpleNamespace(llm_config=config(provider))
    coordinator = SimpleNamespace(_model_name="main-capsule")

    resolve = None
    for value in vars(chunking).values():
        if isinstance(value, type) and "_resolve_capsule_fallback_model" in vars(value):
            resolve = vars(value)["_resolve_capsule_fallback_model"]
    assert resolve is not None
    assert resolve(coordinator, ctx) == "backup-model"
