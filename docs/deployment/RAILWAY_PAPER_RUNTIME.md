# Railway paper-runtime service

The repository-level `Procfile` selects
`scripts/railway_paper_entrypoint.py` as the Railway process entrypoint.
Railpack recognizes the Procfile process declaration; this avoids adding a
new `railway.json`/Config-as-Code dependency.
The wrapper forces `EXECUTION_MODE=PAPER`, `PAPER_MODE=true`,
`LIVE_MODE=false`, `LIVE_EXECUTE=false`, and `ALLOW_LIVE=false` before
loading the application. This service therefore cannot be used to arm live
exchange order writing through Railway environment-variable drift.

## Operational boundary

- This entrypoint starts the canonical paper runtime; it does not claim that
  a verified strategy-candle feed is available. The runtime retains its
  existing fail-closed feed behavior and reports when no verified feed is
  wired.
- The Control API remains disabled unless `CONTROL_API_ENABLED=true` and a
  non-empty `CONTROL_API_TOKEN` are provisioned. It binds to loopback by
  default.
- The remote dashboard gateway remains disabled unless explicitly
  configured. Enabling it requires a local Control API token, at least one
  role token (use VIEW for a read-only dashboard), and a valid TLS
  certificate/key pair. Do not disable TLS or expose the localhost Control
  API directly to the public network.
- A Procfile process declaration does not provision secrets, create a
  public domain, connect the Vercel dashboard, or certify paper-data quality.
  Those remain separate operator/integration gates.

## Activation sequence

1. Review the Railway service's source branch and ensure it tracks `main`.
2. Confirm the build uses the repository-pinned Python version and
   `requirements.txt`.
3. Provision secrets through Railway's secret manager; never put tokens or
   private keys in Git. Keep the Control API bound to loopback.
4. Configure a TLS-terminated, authenticated gateway boundary before
   enabling remote dashboard access. The gateway's own TLS mode requires
   certificate and key files; Railway's edge TLS termination must not be
   assumed to provide those files to the container.
5. Only then configure the service's public/private networking and health
   checks. Do not treat a running process or a preview deployment as proof
   of a connected dashboard or a verified trading feed.

No production deployment is performed by this repository change.
