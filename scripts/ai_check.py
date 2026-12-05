"""Test the AI gateway with the settings in .env (no API server needed).

Run with:  scripts\\ai_check.ps1               chat and embeddings
           scripts\\ai_check.ps1 --part chat   only the chat deployment
           scripts\\ai_check.ps1 --part embed  only the embedding deployment

With AI_PROVIDER=fake nothing leaves this machine. With AI_PROVIDER=foundry it sends one tiny
request per deployment to your Foundry resource (a few tokens; no student data).
Exit code 0 = every tested part works, 1 = a problem.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def line(ok: bool | None, label: str, detail: str = "") -> str:
    tag = "[ OK ]" if ok else ("[WARN]" if ok is None else "[FAIL]")
    return f"{tag} {label:<18} {detail}".rstrip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ai_check", description="Test the AI deployments")
    parser.add_argument("--part", choices=["chat", "embed", "both"], default="both")
    args = parser.parse_args(argv)

    from app.ai.check import run_check, status_summary
    from app.ai.gateway import build_gateway
    from app.core.config import get_settings
    from app.core.logging import setup_logging

    settings = get_settings()
    setup_logging(settings)
    gateway = build_gateway(settings)
    status = status_summary(settings, gateway)

    print("Lead Qualification Agent - AI check")
    print("-" * 60)
    if settings.ai_provider == "fake":
        print(
            line(None, "Provider", "fake (offline answers; set AI_PROVIDER=foundry for real calls)")
        )
    else:
        print(line(True, "Provider", f"foundry ({status['endpoint_host'] or 'no endpoint'})"))
        print(
            line(True, "Chat deployment", f"{status['chat_deployment']} via {status['chat_api']}")
        )
        print(line(True, "Embed deployment", str(status["embed_deployment"] or "not set")))
        for problem in status["problems"]:
            print(line(False, "Setting", problem))
    if settings.ai_daily_budget_inr is not None:
        spent = status["spent_today_inr"]
        spent_text = "unknown (Memurai unavailable)" if spent is None else f"{spent} INR"
        print(
            line(True, "Daily cap", f"{settings.ai_daily_budget_inr} INR, spent today {spent_text}")
        )

    results = run_check(gateway, args.part)
    for name, result in results.items():
        if result.ok:
            detail = (
                f"{result.detail}; {result.model}, {result.latency_ms} ms, "
                f"{result.tokens_in}+{result.tokens_out} tokens, {result.cost_inr} INR"
            )
        else:
            detail = f"{result.error_code}: {result.detail}"
        print(line(result.ok, name.capitalize(), detail))

    print("-" * 60)
    if all(r.ok for r in results.values()):
        print("AI check passed.")
        return 0
    print("AI check failed. See the [FAIL] lines above.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
