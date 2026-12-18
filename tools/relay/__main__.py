"""Relay provider CLI.

    python -m tools.relay check            validate config + env vars (no network)
    python -m tools.relay list             tools built from the config, with capabilities
    python -m tools.relay models --relay R list model ids the relay serves to your key (GET /models, free)
    python -m tools.relay route            show per-kind default channels
    python -m tools.relay route --kind video --tool TOOL                     switch a default by tool name
    python -m tools.relay route --kind video --relay R --model MODEL_ID      switch a default by site + model ID
    python -m tools.relay add-model --relay R --model MODEL_ID --from TPL    clone same-relay protocol for a new model ID
    python -m tools.relay resume JOB.json  resume a pending job (polls + downloads, never resubmits)
    python -m tools.relay mock-server      run the loopback mock relay for manual testing

Output never contains key values — only env var names and whether they are set.
"""

from __future__ import annotations

import argparse
import json
import sys
import time


def _print(obj) -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace") if hasattr(sys.stdout, "reconfigure") else None
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def cmd_check(_args) -> int:
    from tools.relay.config import config_path, load_relay_config

    path = config_path()
    try:
        config = load_relay_config(use_cache=False)
    except Exception as exc:  # noqa: BLE001
        _print({"config_path": str(path), "ok": False, "error": str(exc)})
        return 1
    relays = {
        name: {
            "base_url": relay.base_url,
            "api_key_env": relay.api_key_env,
            "api_key_set": bool(relay.api_key()),
            "live": relay.live,
            "billing_enabled": relay.billing_enabled,
            "proxy_from_env": relay.trust_env_proxy,
        }
        for name, relay in config.relays.items()
    }
    models = [
        {
            "tool": m.tool_name,
            "kind": m.kind,
            "relay": m.relay.name,
            "model": m.model,
            "protocol": m.protocol,
            "endpoint": m.endpoint,
            "capabilities": sorted(m.capabilities),
            "image_input": m.image_input,
            "priced": m.pricing.configured,
        }
        for m in config.models
    ]
    warnings = []
    for m in config.models:
        if not m.pricing.configured and m.kind != "text":
            warnings.append(f"{m.tool_name}: no pricing — calls need allow_unpriced=true and budget cannot track them")
    for name, info in relays.items():
        if not info["api_key_set"]:
            warnings.append(f"relay {name}: {info['api_key_env']} is not set in the environment/.env")
        if not info["billing_enabled"]:
            warnings.append(f"relay {name}: live is false — real calls refused until you enable it")
    _print({
        "config_path": str(path),
        "exists": path.is_file(),
        "ok": not config.errors,
        "paid_provider_policy": config.routing.effective_policy,
        "default_tools": config.routing.default_tools,
        "relays": relays,
        "models": models,
        "errors": config.errors,
        "warnings": warnings,
    })
    return 0 if not config.errors else 1


def cmd_list(_args) -> int:
    from tools.tool_registry import registry

    registry.discover()
    rows = []
    for tool in registry._tools.values():
        if not getattr(tool, "is_relay_tool", False):
            continue
        info = tool.get_info()
        rows.append({
            "tool": tool.name,
            "capability": tool.capability,
            "hosting_provider": tool.hosting_provider,
            "model": tool.relay_model.model,
            "status": info["status"],
            "status_reason": info.get("status_reason"),
            "supports": {k: v for k, v in tool.supports.items() if isinstance(v, bool)},
            "unsupported": info["relay"]["unsupported_capabilities"],
        })
    _print(sorted(rows, key=lambda r: r["tool"]))
    return 0


def _write_yaml_atomic(path, data) -> None:
    import os
    import tempfile
    from pathlib import Path

    import yaml

    target = Path(path)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=target.parent,
            prefix=target.name + ".", suffix=".tmp", delete=False,
        ) as f:
            temp_path = Path(f.name)
            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
        os.replace(temp_path, target)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def cmd_models(args) -> int:
    from tools.relay.config import load_relay_config
    from tools.relay.engine import RelayHTTP

    config = load_relay_config(use_cache=False)
    matched = config.resolve_relays(args.relay)
    matched_names = {r.name for r in matched}
    relay_models = [m for m in config.models if m.relay.name in matched_names]
    if not relay_models:
        _print({
            "error": f"no models configured for relay {args.relay!r}",
            "available_relays": sorted(config.relays.keys()),
        })
        return 1
    model = next((m for m in relay_models if m.protocol.startswith("openai")), relay_models[0])
    http = RelayHTTP(model)
    try:
        payload = http.get_json("/models")
    except Exception as exc:  # noqa: BLE001
        _print({"relay": model.relay.name, "error": http.redact(str(exc))})
        return 1
    ids = sorted(str(item.get("id") or item.get("model")) for item in payload.get("data", []) if isinstance(item, dict))
    configured = {m.model for m in relay_models}
    _print({
        "relay": model.relay.name,
        "endpoint": model.endpoint,
        "served_model_ids": ids,
        "configured_but_not_served": sorted(configured - set(ids)) if ids else "relay did not list models",
    })
    return 0


def cmd_route(args) -> int:
    """Change one default without deleting any provider or touching old jobs."""
    import yaml
    from tools.relay.config import config_path, load_relay_config, parse_relay_config

    path = config_path()
    config = load_relay_config(use_cache=False)
    switched = None
    if args.kind or args.tool or args.relay or args.model:
        if args.tool and (args.relay or args.model):
            _print({"error": "pass either --tool OR --relay/--model, not both"})
            return 1
        if args.tool:
            if not args.kind:
                _print({"error": "--kind and --tool must be provided together"})
                return 1
            target = config.get_model(args.tool)
            if target is None or target.kind != args.kind:
                _print({"error": f"{args.tool!r} is not a configured {args.kind} tool"})
                return 1
            kind = args.kind
        elif args.relay or args.model:
            matches = config.find_models(kind=args.kind, relay=args.relay, model=args.model)
            if not args.kind:
                matches = [m for m in matches if m.kind in {"image", "video", "tts"}]
            if not matches:
                on_relay = config.find_models(kind=args.kind, relay=args.relay) if args.relay else []
                _print({
                    "error": (
                        f"no configured {args.kind or 'media'} model matched "
                        f"relay={args.relay!r} model={args.model!r}"
                    ),
                    "available_on_relay": [
                        {"tool": m.tool_name, "relay": m.relay.name, "kind": m.kind, "model": m.model}
                        for m in on_relay
                    ],
                    "hint": (
                        "If this is a new model ID on an existing relay, register it with: "
                        "python -m tools.relay add-model --relay <relay> --model <model_id> --from <template_tool> --verify --set-default"
                    ),
                })
                return 1
            if len(matches) > 1:
                _print({
                    "error": "multiple models matched; specify --kind, --relay, and --model (or --tool)",
                    "candidates": [
                        {"tool": m.tool_name, "relay": m.relay.name, "kind": m.kind, "model": m.model}
                        for m in matches
                    ],
                })
                return 1
            target = matches[0]
            kind = args.kind or target.kind
            if kind not in {"image", "video", "tts"}:
                _print({"error": f"{target.tool_name!r} has kind {kind!r}, which cannot be set as default"})
                return 1
        else:
            _print({"error": "--kind requires --tool or --relay/--model"})
            return 1

        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        data.setdefault("routing", {}).setdefault("default_tools", {})[kind] = target.tool_name
        updated = parse_relay_config(data, path)
        if updated.errors:
            _print({"errors": updated.errors})
            return 1
        _write_yaml_atomic(path, data)
        config = load_relay_config(use_cache=False)
        switched = {
            "kind": kind,
            "tool": target.tool_name,
            "relay": target.relay.name,
            "model": target.model,
        }
    out = {
        "config_path": str(path),
        "default_tools": config.routing.default_tools,
        "note": "Explicit project routes override defaults; existing jobs stay on their original relay.",
    }
    if switched:
        out["switched"] = switched
    _print(out)
    return 0


def cmd_add_model(args) -> int:
    """Register a new model ID on an existing relay by cloning a same-relay protocol template."""
    import copy

    import yaml
    from tools.relay.config import config_path, load_relay_config, parse_relay_config, slugify
    from tools.relay.engine import RelayHTTP

    path = config_path()
    if not path.is_file():
        _print({"error": f"relay config file not found: {path}"})
        return 1
    config = load_relay_config(use_cache=False)
    matched_relays = config.resolve_relays(args.relay)
    if not matched_relays:
        _print({
            "error": f"relay {args.relay!r} not found",
            "available_relays": sorted(config.relays.keys()),
        })
        return 1

    # Locate the template model on the resolved relay(s)
    if args.from_model:
        templates = config.find_models(kind=args.kind, relay=args.relay, model=args.from_model)
    else:
        templates = config.find_models(kind=args.kind, relay=args.relay)
        if not args.kind:
            templates = [m for m in templates if m.kind in {"image", "video", "tts"}]
    if not templates:
        _print({
            "error": f"no template model found on relay {args.relay!r} matching --from={args.from_model!r}",
            "available_templates": [
                {"tool": m.tool_name, "relay": m.relay.name, "kind": m.kind, "model": m.model}
                for m in config.find_models(kind=args.kind, relay=args.relay)
            ],
        })
        return 1
    if len(templates) > 1:
        _print({
            "error": "multiple template models on this relay; pass --from <template_tool_or_model>",
            "available_templates": [
                {"tool": m.tool_name, "relay": m.relay.name, "kind": m.kind, "model": m.model}
                for m in templates
            ],
        })
        return 1
    template = templates[0]
    relay_name = template.relay.name

    # Refuse duplicate model ID on the same relay
    existing = [
        m for m in config.models
        if m.relay.name == relay_name and m.model.lower() == args.model.strip().lower()
    ]
    if existing:
        _print({
            "error": f"model {args.model!r} is already configured on relay {relay_name!r} as {existing[0].tool_name!r}",
            "existing_tool": existing[0].tool_name,
            "hint": f"Use: python -m tools.relay route --kind {existing[0].kind} --relay {relay_name} --model {existing[0].model}",
        })
        return 1

    if args.verify:
        http = RelayHTTP(template)
        try:
            payload = http.get_json("/models")
        except Exception as exc:  # noqa: BLE001
            _print({"relay": relay_name, "error": f"GET /models verification failed: {http.redact(str(exc))}"})
            return 1
        ids = {str(item.get("id") or item.get("model")) for item in payload.get("data", []) if isinstance(item, dict)}
        if ids and args.model not in ids:
            close = sorted(i for i in ids if args.model.lower() in i.lower() or i.lower() in args.model.lower())[:10]
            _print({
                "error": f"model {args.model!r} was not returned by {template.endpoint}/models",
                "similar_served_models": close,
            })
            return 1

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw_models = data.get("relays", {}).get(relay_name, {}).get("models") or []
    raw_tpl = next(
        (
            item for item in raw_models
            if isinstance(item, dict) and (
                item.get("tool_name") == template.tool_name
                or str(item.get("model") or "") == template.model
            )
        ),
        None,
    )
    if raw_tpl is None:
        _print({"error": f"could not locate raw template entry for {template.tool_name!r} in {path}"})
        return 1

    new_entry = copy.deepcopy(raw_tpl)
    model_id = args.model.strip()
    model_slug = slugify(model_id)
    tool_name = args.tool_name.strip() if args.tool_name else f"relay_{slugify(relay_name)}_{model_slug}"
    new_entry["name"] = model_slug.replace("_", "-")
    new_entry["tool_name"] = tool_name
    new_entry["model"] = model_id
    new_entry.pop("aliases", None)
    new_entry.pop("best_for", None)
    new_entry.pop("not_good_for", None)
    if args.resolution:
        res = args.resolution.strip()
        new_entry.setdefault("defaults", {})["resolution"] = res
        limits = new_entry.setdefault("limits", {})
        if "resolutions" in limits and res not in limits["resolutions"]:
            limits["resolutions"] = [res]
    if args.resolutions:
        res_list = [r.strip() for r in args.resolutions.split(",") if r.strip()]
        if res_list:
            new_entry.setdefault("limits", {})["resolutions"] = res_list
            if not args.resolution:
                new_entry.setdefault("defaults", {})["resolution"] = res_list[0]

    # Never silently copy another model's price; only set pricing if explicitly provided.
    has_price = any(v is not None for v in (args.per_second, args.per_request, args.per_image))
    if has_price:
        pricing: dict = {"currency": (args.currency or template.pricing.currency or "USD").upper()}
        if args.per_second is not None:
            pricing["per_second"] = args.per_second
        if args.per_request is not None:
            pricing["per_request"] = args.per_request
        if args.per_image is not None:
            pricing["per_image"] = args.per_image
        new_entry["pricing"] = pricing
    else:
        new_entry["pricing"] = {}

    raw_models.append(new_entry)
    if args.set_default:
        if template.kind not in {"image", "video", "tts"}:
            _print({"error": f"cannot set default for kind {template.kind!r}"})
            return 1
        data.setdefault("routing", {}).setdefault("default_tools", {})[template.kind] = tool_name

    updated = parse_relay_config(data, path)
    if updated.errors:
        _print({"errors": updated.errors})
        return 1
    _write_yaml_atomic(path, data)
    out = {
        "config_path": str(path),
        "added": {
            "tool": tool_name,
            "relay": relay_name,
            "kind": template.kind,
            "model": model_id,
            "cloned_from": template.tool_name,
            "priced": has_price,
        },
        "default_tools": updated.routing.default_tools,
    }
    if not has_price:
        out["warning"] = "No pricing provided — model registered as unpriced; confirm pricing before paid generation."
    _print(out)
    return 0


def cmd_resume(args) -> int:
    from pathlib import Path

    from tools.relay.engine import load_job
    from tools.tool_registry import registry

    job_path = Path(args.job_path)
    job = load_job(job_path)
    if not job:
        _print({"error": f"job file not found: {job_path}"})
        return 1
    registry.discover()
    tool = registry.get(job["tool"])
    if tool is None:
        _print({"error": f"tool {job['tool']} is not registered (relay config changed?)"})
        return 1
    result = tool.execute({"job_path": str(job_path), "resume_job": {"job_path": str(job_path)},
                           "output_path": job["output_path"], "prompt": "", "text": "",
                           **({"poll_timeout_seconds": args.timeout} if args.timeout else {})})
    _print({"success": result.success, "error": result.error, "data": result.data, "cost_usd": result.cost_usd})
    return 0 if result.success else 2


def cmd_mock(args) -> int:
    from tools.relay.mock_server import MockRelay

    relay = MockRelay(expected_key=args.key, port=args.port).start()
    print(f"mock relay listening on {relay.url}  (Authorization: Bearer {args.key or '<any>'})")
    print("Point a relay's base_url at it; loopback relays are always allowed without live: true. Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        relay.stop()
    return 0


def main(argv=None) -> int:
    import tools.base_tool  # noqa: F401 — loads .env so key presence is reported correctly

    parser = argparse.ArgumentParser(prog="python -m tools.relay", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    p = sub.add_parser("models")
    p.add_argument("--relay", required=True)
    p.set_defaults(fn=cmd_models)
    p = sub.add_parser("route")
    p.add_argument("--kind", choices=["image", "video", "tts"])
    p.add_argument("--tool")
    p.add_argument("--relay", help="relay name or alias (e.g. eva, tokenshop, omniakey, poyo)")
    p.add_argument("--model", help="upstream model ID or alias (e.g. tj-sd2.5-flash-720p, grok-imagine-video-1.5)")
    p.set_defaults(fn=cmd_route)
    p = sub.add_parser("add-model")
    p.add_argument("--relay", required=True, help="existing relay name or alias")
    p.add_argument("--model", required=True, help="exact upstream model ID to register")
    p.add_argument("--from", dest="from_model", help="same-relay template tool name or model ID to clone protocol from")
    p.add_argument("--kind", choices=["image", "video", "tts"])
    p.add_argument("--tool-name", help="optional custom snake_case tool_name")
    p.add_argument("--resolution", help="default resolution override (e.g. 720p, 1080p)")
    p.add_argument("--resolutions", help="comma-separated allowed resolutions override (e.g. 720p,1080p)")
    p.add_argument("--currency", choices=["CNY", "USD"])
    p.add_argument("--per-second", type=float)
    p.add_argument("--per-request", type=float)
    p.add_argument("--per-image", type=float)
    p.add_argument("--verify", action="store_true", help="verify model ID exists via free GET /models before writing")
    p.add_argument("--set-default", action="store_true", help="also set this new model as default for its kind")
    p.set_defaults(fn=cmd_add_model)
    p = sub.add_parser("resume")
    p.add_argument("job_path")
    p.add_argument("--timeout", type=float, default=None, help="poll timeout seconds for this resume")
    p.set_defaults(fn=cmd_resume)
    p = sub.add_parser("mock-server")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--key", default="test-key")
    p.set_defaults(fn=cmd_mock)
    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
