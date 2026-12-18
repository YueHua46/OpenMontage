"""Channel defaults must not bill a different relay or change another media kind."""
from types import SimpleNamespace

import pytest
import yaml

from tools.base_tool import ToolRuntime, ToolStatus
from tools.provider_routing import filter_explicit_route, no_provider_message
from tools.relay.config import RelayConfigError, RoutingPolicy, parse_relay_config


class Provider:
    runtime = ToolRuntime.API
    is_relay_tool = True

    def __init__(self, name, host, kind="video", model="grok"):
        self.name, self.provider, self.hosting_provider = name, host, host
        self.capability = {"video": "video_generation", "image": "image_generation"}[kind]
        self.input_schema = {"properties": {"model": {"enum": [model]}}}

    def get_info(self):
        return {}

    def get_status(self):
        return ToolStatus.AVAILABLE


@pytest.fixture
def channels(monkeypatch):
    cfg = SimpleNamespace(routing=RoutingPolicy("relay_only", {"image": "tokenshop_image", "video": "chiyi_video"}))
    monkeypatch.setattr("tools.relay.config.try_load_relay_config", lambda: cfg)
    return cfg, Provider("tokenshop_video", "tokenshop"), Provider("chiyi_video", "chiyi")


def test_model_name_does_not_escape_default_channel(channels):
    _, old, new = channels
    assert filter_explicit_route({"model": "grok"}, [old, new]) == [new]


def test_image_and_video_defaults_are_independent(channels):
    _, old, new = channels
    image = Provider("tokenshop_image", "tokenshop", "image", "gpt-image")
    assert filter_explicit_route({}, [old, new]) == [new]
    assert filter_explicit_route({}, [image]) == [image]


@pytest.mark.parametrize("route", [{"preferred_tool": "tokenshop_video"}, {"hosting_provider": "tokenshop"}])
def test_explicit_project_route_overrides_new_default(channels, route):
    _, old, new = channels
    assert filter_explicit_route(route, [old, new]) == [old]


def test_other_model_stays_on_default_channel(channels):
    _, old, new = channels
    other = Provider("chiyi_other", "chiyi", model="other")
    competitor = Provider("tokenshop_other", "tokenshop", model="other")
    assert filter_explicit_route({"model": "other"}, [old, new, other, competitor]) == [other]


def test_missing_default_never_falls_back_to_billable_alternative(channels):
    _, old, _ = channels
    assert filter_explicit_route({}, [old]) == []
    assert filter_explicit_route({"model": "grok"}, [old]) == []
    assert "no automatic channel fallback" in no_provider_message("Unavailable.", {}, [old])


def config():
    def relay(model, protocol, caps):
        return {"base_url": "https://example.org", "api_key_env": "EXAMPLE_KEY", "models": [{"model": model, "protocol": protocol, "capabilities": caps}]}
    return {"routing": {"default_tools": {"image": "relay_img_gpt", "video": "relay_new_grok"}}, "relays": {
        "img": relay("gpt", "openai_images", ["text_to_image"]),
        "old": relay("grok", "openai_videos", ["text_to_video"]),
        "new": relay("grok", "openai_videos", ["text_to_video"]),
    }}


def test_mismatched_default_is_a_configuration_error():
    data = config()
    data["routing"]["default_tools"]["video"] = "relay_img_gpt"
    assert "configured video tool" in parse_relay_config(data).errors[0]


@pytest.mark.parametrize("value", ["video", {"bad_kind": "x"}, {"video": 12}])
def test_malformed_defaults_fail_before_routing(value):
    data = config()
    data["routing"]["default_tools"] = value
    with pytest.raises(RelayConfigError):
        parse_relay_config(data)


def test_switch_back_and_forth_preserves_image_provider_and_history(tmp_path, monkeypatch, capsys):
    from tools.relay.__main__ import main

    path = tmp_path / "relays.yaml"
    path.write_text(yaml.safe_dump(config()), encoding="utf-8")
    job = tmp_path / "old-job.json"
    job.write_text('{"tool":"relay_old_grok","task_id":"original-task"}', encoding="utf-8")
    original_job = job.read_bytes()
    monkeypatch.setenv("OPENMONTAGE_RELAY_CONFIG", str(path))
    for name in ("relay_old_grok", "relay_new_grok"):
        assert main(["route", "--kind", "video", "--tool", name]) == 0
        updated = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert updated["routing"]["default_tools"] == {"image": "relay_img_gpt", "video": name}
        assert len(updated["relays"]) == 3
        assert job.read_bytes() == original_job
    assert "original-task" not in capsys.readouterr().out


def test_invalid_switch_does_not_change_configuration(tmp_path, monkeypatch):
    from tools.relay.__main__ import main

    path = tmp_path / "relays.yaml"
    path.write_text(yaml.safe_dump(config()), encoding="utf-8")
    original = path.read_bytes()
    monkeypatch.setenv("OPENMONTAGE_RELAY_CONFIG", str(path))
    assert main(["route", "--kind", "video", "--tool", "relay_img_gpt"]) == 1
    assert path.read_bytes() == original


def multi_site_config():
    return {
        "routing": {
            "paid_provider_policy": "relay_only",
            "default_tools": {
                "image": "relay_tststs_nano_banana",
                "video": "relay_tststs_grok",
            },
        },
        "relays": {
            "tststs": {
                "aliases": ["tokenshop"],
                "base_url": "https://vvvvvip.tststs.shop",
                "api_key_env": "TSTSTS_KEY",
                "models": [
                    {
                        "tool_name": "relay_tststs_nano_banana",
                        "model": "gemini-nano-banana-2.1",
                        "protocol": "openai_images",
                        "capabilities": ["text_to_image", "image_to_image"],
                        "pricing": {"currency": "CNY", "per_image": 0.08},
                    }
                ],
            },
            "tststs-video": {
                "aliases": ["tokenshop", "tststs"],
                "base_url": "https://vvvvvip.tststs.shop",
                "api_key_env": "TSTSTS_KEY",
                "models": [
                    {
                        "tool_name": "relay_tststs_grok",
                        "model": "grok-imagine-video-1.5",
                        "protocol": "openai_videos",
                        "capabilities": ["text_to_video", "image_to_video"],
                        "pricing": {"currency": "CNY", "per_second": 0.09},
                    }
                ],
            },
            "eva": {
                "aliases": ["eveapis"],
                "base_url": "https://api.eveapis.com",
                "api_key_env": "EVA_KEY",
                "models": [
                    {
                        "tool_name": "relay_eva_tj_sd2_5_flash_720p",
                        "model": "tj-sd2.5-flash-720p",
                        "protocol": "generic_async",
                        "kind": "video",
                        "capabilities": ["text_to_video", "image_to_video", "first_last_frame", "reference_to_video"],
                        "image_input": "upload",
                        "limits": {
                            "duration_range": [4, 30],
                            "resolutions": ["720p"],
                            "first_last_frame_exclusive_with_refs": True,
                        },
                        "defaults": {"duration": 8, "resolution": "720p", "aspect_ratio": "16:9"},
                        "pricing": {"currency": "CNY", "per_second_by_resolution": {"720P": 0.196}},
                        "request": {
                            "submit": {
                                "method": "POST",
                                "path": "/videos",
                                "body": {
                                    "model": "{{model}}",
                                    "prompt": "{{prompt}}",
                                    "reference_assets": "{{reference_assets}}",
                                },
                            },
                            "poll": {
                                "method": "GET",
                                "path": "/videos/{task_id}",
                                "status": "status",
                                "success": ["completed"],
                                "failure": ["failed"],
                                "result_url": "video_url",
                            },
                        },
                    }
                ],
            },
        },
    }


def test_route_switch_by_relay_alias_and_model_id(tmp_path, monkeypatch):
    from tools.relay.__main__ import main

    path = tmp_path / "relays.yaml"
    path.write_text(yaml.safe_dump(multi_site_config()), encoding="utf-8")
    monkeypatch.setenv("OPENMONTAGE_RELAY_CONFIG", str(path))

    assert main(["route", "--kind", "video", "--relay", "eva", "--model", "tj-sd2.5-flash-720p"]) == 0
    updated = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert updated["routing"]["default_tools"]["video"] == "relay_eva_tj_sd2_5_flash_720p"
    assert updated["routing"]["default_tools"]["image"] == "relay_tststs_nano_banana"

    # Switch back via site alias `tokenshop`
    assert main(["route", "--kind", "video", "--relay", "tokenshop", "--model", "grok-imagine-video-1.5"]) == 0
    updated = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert updated["routing"]["default_tools"]["video"] == "relay_tststs_grok"

    # Unknown model leaves config untouched
    before = path.read_bytes()
    assert main(["route", "--kind", "video", "--relay", "eva", "--model", "does-not-exist"]) == 1
    assert path.read_bytes() == before


def test_add_model_clones_protocol_clears_stale_price_and_can_set_default(tmp_path, monkeypatch):
    from tools.relay.__main__ import main

    path = tmp_path / "relays.yaml"
    path.write_text(yaml.safe_dump(multi_site_config()), encoding="utf-8")
    monkeypatch.setenv("OPENMONTAGE_RELAY_CONFIG", str(path))

    assert main([
        "add-model",
        "--relay", "eva",
        "--model", "tj-sd2.5-1080p",
        "--from", "tj-sd2.5-flash-720p",
        "--resolution", "1080p",
        "--set-default",
    ]) == 0
    updated = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert updated["routing"]["default_tools"]["video"] == "relay_eva_tj_sd2_5_1080p"
    eva_models = updated["relays"]["eva"]["models"]
    added = next(m for m in eva_models if m["model"] == "tj-sd2.5-1080p")
    assert added["pricing"] == {}  # never silently copies old model pricing
    assert added["defaults"]["resolution"] == "1080p"

    # Duplicate registration is rejected
    assert main(["add-model", "--relay", "eva", "--model", "tj-sd2.5-1080p", "--from", "tj-sd2.5-flash-720p"]) == 1


def test_sync_merge_preserves_personal_default_tools(tmp_path):
    import importlib.util
    from pathlib import Path

    script = Path(__file__).resolve().parents[2] / ".agents/skills/openmontage/scripts/sync_local_skill.py"
    spec = importlib.util.spec_from_file_location("sync_local_skill", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    local_data = multi_site_config()
    local_data["routing"]["default_tools"]["video"] = "relay_eva_tj_sd2_5_flash_720p"
    team_data = multi_site_config()
    team_data["relays"]["eva"]["models"].append({
        "tool_name": "relay_eva_new_model",
        "model": "eva-new-model",
        "protocol": "openai_videos",
        "capabilities": ["text_to_video"],
        "pricing": {"currency": "CNY", "per_request": 1.0},
    })

    local_cfg = tmp_path / "relay_providers.yaml"
    team_cfg = tmp_path / "relay_providers.team.yaml"
    local_cfg.write_text(yaml.safe_dump(local_data), encoding="utf-8")
    team_cfg.write_text(yaml.safe_dump(team_data), encoding="utf-8")

    changed, added = mod.merge_team_relay_config(team_cfg, local_cfg, Path(__file__).resolve().parents[2])
    assert changed is True
    assert "eva/eva-new-model" in added
    merged = yaml.safe_load(local_cfg.read_text(encoding="utf-8"))
    # Colleague's personal default video choice stays intact!
    assert merged["routing"]["default_tools"]["video"] == "relay_eva_tj_sd2_5_flash_720p"
    assert any(m["model"] == "eva-new-model" for m in merged["relays"]["eva"]["models"])


def test_first_last_frame_cannot_mix_with_reference_images(tmp_path, monkeypatch):
    from tools.video.relay_video import RelayVideo

    cfg = parse_relay_config(multi_site_config())
    model = cfg.get_model("relay_eva_tj_sd2_5_flash_720p")
    tool = RelayVideo(model)
    monkeypatch.setenv("EVA_KEY", "test-key")
    img = tmp_path / "f.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")
    res = tool.execute({
        "prompt": "test",
        "operation": "reference_to_video",
        "first_frame_path": str(img),
        "last_frame_path": str(img),
        "reference_image_paths": [str(img)],
        "output_path": str(tmp_path / "out.mp4"),
        "dry_run": True,
    })
    assert res.success is False
    assert "last_frame" in res.error or "mix" in res.error
