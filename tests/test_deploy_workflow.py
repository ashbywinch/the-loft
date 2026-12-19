"""One protected CI path deploys remote code, and deployment is gate-first."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _workflow(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def test_deploy_workflow_is_the_single_manual_and_release_path() -> None:
    deploy = _workflow("deploy-remote.yml")
    raw = (ROOT / ".github" / "workflows" / "deploy-remote.yml").read_text(encoding="utf-8")
    assert "  workflow_dispatch:" in raw and "  workflow_call:" in raw
    jobs = deploy["jobs"]
    assert "gate" not in jobs
    assert "guard" in jobs["verify"]["needs"]
    assert "build" not in jobs
    verify_steps = jobs["verify"]["steps"]
    verify_run = "\n".join(str(step.get("run", "")) for step in verify_steps)
    assert "build-and-test" in verify_run and "check-runs" in verify_run
    assert "actions/workflows/ci.yml/runs" in verify_run
    assert "ci.yml" not in raw or "actions/workflows/ci.yml" in raw
    assert "verify" in jobs["deploy-pages"]["needs"]
    assert "verify" in jobs["deploy-worker"]["needs"]
    assert set(jobs["smoke"]["needs"]) == {"deploy-pages", "deploy-worker"}
    guard = jobs["guard"]
    assert "if" not in guard
    assert any("non-main" in str(step.get("name", "")) for step in guard["steps"])
    release = _workflow("release.yml")
    assert release["jobs"]["deploy"]["uses"] == "./.github/workflows/deploy-remote.yml"
    assert "publish" in release["jobs"]


def test_the_static_app_is_built_once_and_deployed_from_the_artifact() -> None:
    ci = _workflow("ci.yml")
    ci_steps = ci["jobs"]["build-and-test"]["steps"]
    upload_names = [
        step.get("with", {}).get("name", "") for step in ci_steps if step.get("uses") == "actions/upload-artifact@v4"
    ]
    assert "remote-app-${{ github.sha }}" in upload_names
    assert "remote-worker-${{ github.sha }}" in upload_names
    assert any("scripts/stage-app.sh" in str(step.get("run", "")) for step in ci_steps)
    assert any("make build-worker-artifact" in str(step.get("run", "")) for step in ci_steps)
    assert "npm install --global" not in (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    deploy = _workflow("deploy-remote.yml")
    pages_steps = deploy["jobs"]["deploy-pages"]["steps"]
    download = next(step for step in pages_steps if "gh run download" in str(step.get("run", "")))
    assert "remote-app-${{ github.sha }}" in download["run"]
    deploy_name = "Deploy the staged static app to Cloudflare Pages"
    deploy_step = next(step for step in pages_steps if step.get("name") == deploy_name)
    assert deploy_step["run"] == "scripts/deploy-app.sh"
    assert "LOFT_STAGE_DIR" in deploy_step["env"]
    worker_steps = deploy["jobs"]["deploy-worker"]["steps"]
    worker_download = next(step for step in worker_steps if "gh run download" in str(step.get("run", "")))
    assert "remote-worker-${{ github.sha }}" in worker_download["run"]
    worker_deploy = next(step for step in worker_steps if step.get("name") == "Deploy the prebuilt remote Worker")
    assert worker_deploy["run"] == "scripts/deploy-worker.sh"
    worker_script = (ROOT / "scripts" / "deploy-worker.sh").read_text(encoding="utf-8")
    assert "--no-bundle" in worker_script and "worker-bundle/index.js" in worker_script
    for name in ("ci.yml", "deploy-remote.yml"):
        text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
        assert "npm install --global" not in text, name
    # The deploy jobs do not rebuild or retest either app.
    all_deploy_runs = "\n".join(
        str(step.get("run", "")) for job in deploy["jobs"].values() for step in job.get("steps", [])
    )
    assert "app-build" not in all_deploy_runs and "coverage" not in all_deploy_runs
    assert "scripts/deploy-worker.sh" in all_deploy_runs


def test_only_the_deploy_workflow_issues_production_deploy_commands() -> None:
    for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        if path.name in ("deploy-remote.yml", "release.yml"):
            continue
        assert "wrangler deploy" not in text and "wrangler pages deploy" not in text, path.name
        assert "scripts/deploy-app.sh" not in text, path.name
    deploy = (ROOT / ".github" / "workflows" / "deploy-remote.yml").read_text(encoding="utf-8")
    assert "scripts/deploy-app.sh" in deploy and "scripts/deploy-worker.sh" in deploy
    assert "wrangler deploy" not in deploy and "wrangler pages deploy" not in deploy


def test_local_deploy_requires_an_explicit_owner_break_glass() -> None:
    script = (ROOT / "scripts" / "deploy-app.sh").read_text(encoding="utf-8")
    assert "GITHUB_ACTIONS" in script
    assert "LOFT_BREAK_GLASS_DEPLOY" in script
    assert "manually supplied CLOUDFLARE_API_TOKEN" in script
    assert "LOFT_STAGE_DIR" in script
    stage = (ROOT / "scripts" / "stage-app.sh").read_text(encoding="utf-8")
    assert "boot-${boot_hash}.js" in stage and "app/_headers" in stage
    worker = (ROOT / "scripts" / "build-worker-artifact.sh").read_text(encoding="utf-8")
    assert "deploy --dry-run --outdir" in worker and "index.js" in worker
    worker_deploy = (ROOT / "scripts" / "deploy-worker.sh").read_text(encoding="utf-8")
    assert "LOFT_BREAK_GLASS_DEPLOY" in worker_deploy and "manually supplied CLOUDFLARE_API_TOKEN" in worker_deploy
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert "install-wrangler:" in makefile and "build-worker-artifact: install-wrangler" in makefile
