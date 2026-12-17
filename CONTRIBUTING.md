# Contributing to Runfold

Thank you for your interest in contributing to **Runfold**. Runfold is an open-source (AGPL-3.0) desktop & web automation workbench designed around a **unified conversational + voice interface**, **deterministic `ctx.*` Python workflows**, **reliable multidimensional data pools**, and a **pluggable native sensory/motor abstraction** (`SensoryMotorProvider`).

## 1. Repository Architecture

- `frontend/src`: React + TypeScript + Tailwind UI shared by the Desktop Workbench and Mobile PWA (`WorkflowEditor`, `Dashboard/HomeAssistant`, `ApprovalsPools`, `Mobile`).
- `backend/app/api`: FastAPI endpoints (`/api/workflows`, `/api/pools`, `/api/runs`, `/api/schedules`, `/api/vault`, `/api/remote`, `/api/mcp`).
- `backend/app/core`: Execution engine (`runner.py`, `step_executor.py`, `code_sync.py`, `script_sdk.py`), unified AI brain (`intent_router.py`, `ai_architect.py`, `ai_agent.py`, `ai_tools.py`), sensory/motor seam (`sensory_motor.py`), and built-in MCP Server (`mcp_server.py`).
- `backend/app/engine`: Modular step registry, `AgentActions` safety gate, `WebSkill` replay cache, event bus, and telemetry.
- `backend/app/storage`: SQLite repositories (`pool_claims.py`, `workflow_versions.py`, `schedule_repo.py`, `memory_repo.py`, etc.).

## 2. Running Isolated Tests (Required Before Every PR)

### Backend Tests (PowerShell)

Always isolate `AUTOFORGE_DATA_DIR` into a temporary directory so local `data/` databases and vault keys are never modified:

```powershell
$previousDataDir = $env:AUTOFORGE_DATA_DIR
Push-Location backend
try {
    $env:AUTOFORGE_DATA_DIR = Join-Path $env:TEMP ("runfold-test-" + [guid]::NewGuid())
    ./.venv/Scripts/python.exe -m unittest discover -s . -p "test_*.py"
} finally {
    $env:AUTOFORGE_DATA_DIR = $previousDataDir
    Pop-Location
}
```

### Frontend Tests, Typecheck & Build

```powershell
Push-Location frontend
node --test --test-concurrency=1 tests/runtime.test.mjs tests/stepTree.test.mjs tests/chatStream.test.mjs
node node_modules/typescript/bin/tsc --noEmit --noUnusedLocals --noUnusedParameters
node node_modules/vite/bin/vite.js build
Pop-Location
```

## 3. Built-in MCP Server Integration

Runfold exposes an MCP (Model Context Protocol, JSON-RPC 2.0) server so external agents (such as Claude Code, Cursor, or Antigravity) can inspect workflows/tables, preview changes safely, or invoke guarded actions:

- **stdio transport**:
  ```powershell
  backend/.venv/Scripts/python.exe -m app.core.mcp_server
  # Or restrict to inspection & static rehearsal only:
  backend/.venv/Scripts/python.exe -m app.core.mcp_server --read-only
  ```
- **HTTP transport**: `POST /api/mcp` (automatically protected by `lan_pin_guard` when accessed outside localhost).

## 4. Native Core (`Stage 2` Rust Extension Contract)

To keep source-only open-source onboarding lightweight while enabling high-speed Windows DXGI/UIA/Audio optimizations:
- All low-level screen/UIA/context calls route through `app.core.sensory_motor.get_sensory_motor()`.
- Optional compiled Rust PyO3 modules (`RUNFOLD_NATIVE_MODULE`, default `runfold_native`) exposing `create_sensory_motor()` are loaded automatically at startup if present, and cleanly fall back to `PythonSensoryMotor` otherwise.
- Any `native-core/` Rust crate contributions must use AGPL-3.0-compatible dependencies (MIT / Apache-2.0 / BSD), document `unsafe` Win32/COM boundaries, and pass `cargo fmt --check`, `cargo clippy -- -D warnings`, and `cargo test`.

## 5. Engineering & Security Standards

1. **No Secrets in Code or Memories**: Never commit API keys, cloud relay tokens, or `.vault.key`. Assistant memories (`assistant_memories`) are strictly for non-secret rules and preferences; credentials belong in `variables` (`is_secret=True`).
2. **Safety Gate Discipline**: Every model-proposed action must pass schema/origin/state validation in `AgentActions` or `ArchitectToolkit` before touching the OS or database. Never add anti-bot/CAPTCHA bypasses.
3. **Preserve Compatibility**: Keep `ctx.*` Python SDK <-> visual step round-trips (`code_sync.py`) lossless and ensure all API changes remain backward-compatible with existing workflows and mobile clients.

## 6. License & Open-Core Scope

Contributions are licensed under [GNU AGPL-3.0](LICENSE). Official Runfold trademarks, icons/brand assets, and hosted cloud relay credentials remain excluded under the Open-Core notice in [LICENSE](LICENSE).
