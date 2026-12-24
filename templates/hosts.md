# Remote Hosts & Deployments (Zero Secrets)

> Document SSH aliases, deployed services, and operational guardrails here.
> **NEVER store private keys, passwords, tokens, or raw `.env` contents in this file.**

## Overview

| Host Alias | Role / Deployed Projects | Connection Channel | OS & Running Services | Guardrail / Notes |
|---|---|---|---|---|
| **prod-example** | Example API (`my-api`) | Direct SSH (`ssh prod-example`) | Ubuntu 24.04 · Docker + PostgreSQL | Read-only first; confirm before restarting production containers |

## Details

### `prod-example`
- App directory: `/srv/my-api`
- Guardrail: Check logs (`docker compose logs --tail=100`) before any restart.
